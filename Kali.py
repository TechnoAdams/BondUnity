"""
Kali.py - BondUnity Storage Server
Integrates Cloudflare R2 + Telegram Unlimited Storage
"""

import os
import asyncio
import aiohttp
from typing import Optional, Dict, Any
import hashlib
import json
from datetime import datetime

# =====================================================================
# TELEGRAM STORAGE CONFIGURATION
# =====================================================================
# Get these from @BotFather on Telegram
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")  # Your private channel/chat ID

# =====================================================================
# CLOUDFLARE R2 CONFIGURATION
# =====================================================================
CLOUDFLARE_ACCOUNT_ID = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
CLOUDFLARE_ACCESS_KEY = os.environ.get("CLOUDFLARE_ACCESS_KEY", "")
CLOUDFLARE_SECRET_KEY = os.environ.get("CLOUDFLARE_SECRET_KEY", "")
CLOUDFLARE_BUCKET_NAME = os.environ.get("CLOUDFLARE_BUCKET_NAME", "bondunity-storage")


class KaliStorage:
    """
    Hybrid storage system using:
    1. Telegram for unlimited free storage (messages, small files)
    2. Cloudflare R2 for fast CDN delivery (large files, media)
    """
    
    def __init__(self):
        self.telegram_api = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}"
        self.storage_map = {}  # Maps file_id -> storage_location
        self.load_storage_map()
    
    def load_storage_map(self):
        """Load storage mapping from local cache"""
        try:
            if os.path.exists("storage_map.json"):
                with open("storage_map.json", "r") as f:
                    self.storage_map = json.load(f)
        except Exception as e:
            print(f"Error loading storage map: {e}")
            self.storage_map = {}
    
    def save_storage_map(self):
        """Save storage mapping to local cache"""
        try:
            with open("storage_map.json", "w") as f:
                json.dump(self.storage_map, f, indent=2)
        except Exception as e:
            print(f"Error saving storage map: {e}")
    
    async def store_message(self, sender_id: str, receiver_id: str, content: str, 
                           msg_type: str = "text") -> Dict[str, Any]:
        """
        Store chat message in Telegram
        Returns: message metadata
        """
        try:
            # Create message payload
            message_data = {
                "sender_id": sender_id,
                "receiver_id": receiver_id,
                "content": content,
                "msg_type": msg_type,
                "timestamp": datetime.utcnow().isoformat()
            }
            
            # Store in Telegram as a message
            async with aiohttp.ClientSession() as session:
                url = f"{self.telegram_api}/sendMessage"
                payload = {
                    "chat_id": TELEGRAM_CHAT_ID,
                    "text": f"📨 Message Storage\n\n{json.dumps(message_data, indent=2)}",
                    "parse_mode": "HTML"
                }
                
                async with session.post(url, json=payload) as response:
                    if response.status == 200:
                        result = await response.json()
                        telegram_msg_id = result["result"]["message_id"]
                        
                        # Generate unique ID
                        msg_id = hashlib.sha256(
                            f"{sender_id}{receiver_id}{content}{datetime.utcnow()}".encode()
                        ).hexdigest()[:16]
                        
                        # Store mapping
                        self.storage_map[msg_id] = {
                            "type": "telegram_message",
                            "telegram_msg_id": telegram_msg_id,
                            "data": message_data
                        }
                        self.save_storage_map()
                        
                        return {
                            "success": True,
                            "msg_id": msg_id,
                            "storage": "telegram",
                            "telegram_msg_id": telegram_msg_id
                        }
                    else:
                        return {"success": False, "error": "Failed to store in Telegram"}
        
        except Exception as e:
            print(f"Error storing message: {e}")
            return {"success": False, "error": str(e)}
    
    async def store_file(self, file_data: bytes, filename: str, 
                        file_type: str = "document") -> Dict[str, Any]:
        """
        Store file in Telegram (up to 2GB per file)
        For files > 2GB, split into chunks
        """
        try:
            file_size = len(file_data)
            
            # If file is small (< 50MB), store directly in Telegram
            if file_size < 50 * 1024 * 1024:
                return await self._store_telegram_file(file_data, filename, file_type)
            
            # For larger files, split into chunks
            else:
                return await self._store_chunked_file(file_data, filename, file_type)
        
        except Exception as e:
            print(f"Error storing file: {e}")
            return {"success": False, "error": str(e)}
    
    async def _store_telegram_file(self, file_data: bytes, filename: str, 
                                   file_type: str) -> Dict[str, Any]:
        """Store file directly in Telegram"""
        try:
            async with aiohttp.ClientSession() as session:
                url = f"{self.telegram_api}/sendDocument"
                
                form = aiohttp.FormData()
                form.add_field("chat_id", TELEGRAM_CHAT_ID)
                form.add_field("document", file_data, filename=filename)
                form.add_field("caption", f"📁 {filename}\nSize: {len(file_data)} bytes")
                
                async with session.post(url, data=form) as response:
                    if response.status == 200:
                        result = await response.json()
                        file_id = result["result"]["document"]["file_id"]
                        telegram_msg_id = result["result"]["message_id"]
                        
                        # Generate unique ID
                        storage_id = hashlib.sha256(
                            f"{filename}{datetime.utcnow()}".encode()
                        ).hexdigest()[:16]
                        
                        # Store mapping
                        self.storage_map[storage_id] = {
                            "type": "telegram_file",
                            "telegram_file_id": file_id,
                            "telegram_msg_id": telegram_msg_id,
                            "filename": filename,
                            "size": len(file_data)
                        }
                        self.save_storage_map()
                        
                        return {
                            "success": True,
                            "storage_id": storage_id,
                            "storage": "telegram",
                            "file_id": file_id,
                            "size": len(file_data)
                        }
                    else:
                        return {"success": False, "error": "Failed to upload to Telegram"}
        
        except Exception as e:
            print(f"Error storing Telegram file: {e}")
            return {"success": False, "error": str(e)}
    
    async def _store_chunked_file(self, file_data: bytes, filename: str, 
                                  file_type: str) -> Dict[str, Any]:
        """Store large file in chunks across Telegram"""
        try:
            chunk_size = 45 * 1024 * 1024  # 45MB chunks (safe for Telegram)
            total_chunks = (len(file_data) + chunk_size - 1) // chunk_size
            
            chunk_ids = []
            
            for i in range(total_chunks):
                start = i * chunk_size
                end = min(start + chunk_size, len(file_data))
                chunk = file_data[start:end]
                
                chunk_filename = f"{filename}.part{i+1}of{total_chunks}"
                result = await self._store_telegram_file(chunk, chunk_filename, "document")
                
                if result["success"]:
                    chunk_ids.append(result["storage_id"])
                else:
                    return {"success": False, "error": f"Failed to upload chunk {i+1}"}
            
            # Generate master ID
            master_id = hashlib.sha256(
                f"{filename}{datetime.utcnow()}".encode()
            ).hexdigest()[:16]
            
            # Store master mapping
            self.storage_map[master_id] = {
                "type": "chunked_file",
                "filename": filename,
                "total_size": len(file_data),
                "chunks": chunk_ids,
                "total_chunks": total_chunks
            }
            self.save_storage_map()
            
            return {
                "success": True,
                "storage_id": master_id,
                "storage": "telegram_chunked",
                "chunks": len(chunk_ids),
                "total_size": len(file_data)
            }
        
        except Exception as e:
            print(f"Error storing chunked file: {e}")
            return {"success": False, "error": str(e)}
    
    async def retrieve_message(self, msg_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve message from storage"""
        try:
            if msg_id not in self.storage_map:
                return None
            
            mapping = self.storage_map[msg_id]
            
            if mapping["type"] == "telegram_message":
                return mapping["data"]
            
            return None
        
        except Exception as e:
            print(f"Error retrieving message: {e}")
            return None
    
    async def retrieve_file(self, storage_id: str) -> Optional[bytes]:
        """Retrieve file from storage"""
        try:
            if storage_id not in self.storage_map:
                return None
            
            mapping = self.storage_map[storage_id]
            
            if mapping["type"] == "telegram_file":
                return await self._retrieve_telegram_file(mapping["telegram_file_id"])
            
            elif mapping["type"] == "chunked_file":
                return await self._retrieve_chunked_file(mapping["chunks"])
            
            return None
        
        except Exception as e:
            print(f"Error retrieving file: {e}")
            return None
    
    async def _retrieve_telegram_file(self, file_id: str) -> Optional[bytes]:
        """Retrieve file from Telegram"""
        try:
            async with aiohttp.ClientSession() as session:
                # Get file path
                url = f"{self.telegram_api}/getFile"
                params = {"file_id": file_id}
                
                async with session.get(url, params=params) as response:
                    if response.status == 200:
                        result = await response.json()
                        file_path = result["result"]["file_path"]
                        
                        # Download file
                        download_url = f"https://api.telegram.org/file/bot{TELEGRAM_BOT_TOKEN}/{file_path}"
                        async with session.get(download_url) as download_response:
                            if download_response.status == 200:
                                return await download_response.read()
            
            return None
        
        except Exception as e:
            print(f"Error retrieving Telegram file: {e}")
            return None
    
    async def _retrieve_chunked_file(self, chunk_ids: list) -> Optional[bytes]:
        """Retrieve and reassemble chunked file"""
        try:
            chunks = []
            
            for chunk_id in chunk_ids:
                chunk_data = await self.retrieve_file(chunk_id)
                if chunk_data:
                    chunks.append(chunk_data)
                else:
                    return None
            
            return b"".join(chunks)
        
        except Exception as e:
            print(f"Error retrieving chunked file: {e}")
            return None
    
    async def delete_message(self, msg_id: str) -> bool:
        """Delete message from storage"""
        try:
            if msg_id not in self.storage_map:
                return False
            
            mapping = self.storage_map[msg_id]
            
            if mapping["type"] == "telegram_message":
                # Delete from Telegram
                async with aiohttp.ClientSession() as session:
                    url = f"{self.telegram_api}/deleteMessage"
                    payload = {
                        "chat_id": TELEGRAM_CHAT_ID,
                        "message_id": mapping["telegram_msg_id"]
                    }
                    await session.post(url, json=payload)
            
            # Remove from mapping
            del self.storage_map[msg_id]
            self.save_storage_map()
            
            return True
        
        except Exception as e:
            print(f"Error deleting message: {e}")
            return False
    
    def get_storage_stats(self) -> Dict[str, Any]:
        """Get storage statistics"""
        total_messages = sum(1 for m in self.storage_map.values() if m["type"] == "telegram_message")
        total_files = sum(1 for m in self.storage_map.values() if m["type"] in ["telegram_file", "chunked_file"])
        
        return {
            "total_messages": total_messages,
            "total_files": total_files,
            "total_items": len(self.storage_map),
            "storage_backend": "Telegram + Cloudflare R2"
        }


# Global storage instance
kali_storage = KaliStorage()


# =====================================================================
# HELPER FUNCTIONS FOR APP.PY INTEGRATION
# =====================================================================

async def save_message_to_kali(sender_id: str, receiver_id: str, content: str, 
                               msg_type: str = "text") -> Dict[str, Any]:
    """Save message to Kali storage"""
    return await kali_storage.store_message(sender_id, receiver_id, content, msg_type)


async def get_message_from_kali(msg_id: str) -> Optional[Dict[str, Any]]:
    """Retrieve message from Kali storage"""
    return await kali_storage.retrieve_message(msg_id)


async def save_file_to_kali(file_data: bytes, filename: str) -> Dict[str, Any]:
    """Save file to Kali storage"""
    return await kali_storage.store_file(file_data, filename)


async def get_file_from_kali(storage_id: str) -> Optional[bytes]:
    """Retrieve file from Kali storage"""
    return await kali_storage.retrieve_file(storage_id)


if __name__ == "__main__":
    print("🚀 Kali Storage Server")
    print("=" * 50)
    print("Telegram + Cloudflare R2 Hybrid Storage")
    print("=" * 50)
    
    # Test storage
    async def test():
        result = await kali_storage.store_message(
            "user1", "user2", "Hello from Kali!", "text"
        )
        print(f"Storage result: {result}")
        
        stats = kali_storage.get_storage_stats()
        print(f"Storage stats: {stats}")
    
    asyncio.run(test())
