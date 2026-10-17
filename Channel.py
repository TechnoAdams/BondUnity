"""
Channel.py - BondUnity Channel Storage System
Stores all channel data in Kali storage with privacy
"""

import os
import json
import uuid
from datetime import datetime
from typing import Dict, List, Optional
import aiofiles

# Kali storage integration
KALI_STORAGE_PATH = os.path.join(os.path.dirname(__file__), 'kali_storage')
CHANNELS_DIR = os.path.join(KALI_STORAGE_PATH, 'channels')
GONDRA_LOG = os.path.join(os.path.dirname(__file__), 'Gondra.txt')

# Ensure directories exist
os.makedirs(CHANNELS_DIR, exist_ok=True)

class ChannelStorage:
    """Handles all channel storage operations with privacy"""
    
    @staticmethod
    async def create_channel(user_id: str, channel_data: Dict) -> str:
        """Create a new channel with privacy"""
        channel_id = str(uuid.uuid4())
        channel_path = os.path.join(CHANNELS_DIR, f"{channel_id}.json")
        
        data = {
            'id': channel_id,
            'owner_id': user_id,
            'name': channel_data.get('name'),
            'bio': channel_data.get('bio', ''),
            'email': channel_data.get('email', ''),
            'age': channel_data.get('age'),
            'birth_year': channel_data.get('birth_year'),
            'privacy': 'private',  # All channels are private
            'created_at': datetime.utcnow().isoformat(),
            'supporters': [],
            'content': []
        }
        
        async with aiofiles.open(channel_path, 'w') as f:
            await f.write(json.dumps(data, indent=2))
        
        # Log to Gondra
        await ChannelStorage.log_to_gondra(f"CHANNEL_CREATED: {channel_id} by {user_id} - {channel_data.get('name')}")
        
        return channel_id
    
    @staticmethod
    async def get_channel(channel_id: str) -> Optional[Dict]:
        """Get channel data"""
        channel_path = os.path.join(CHANNELS_DIR, f"{channel_id}.json")
        
        if not os.path.exists(channel_path):
            return None
        
        async with aiofiles.open(channel_path, 'r') as f:
            content = await f.read()
            return json.loads(content)
    
    @staticmethod
    async def update_channel(channel_id: str, updates: Dict) -> bool:
        """Update channel data"""
        channel = await ChannelStorage.get_channel(channel_id)
        if not channel:
            return False
        
        channel.update(updates)
        channel['updated_at'] = datetime.utcnow().isoformat()
        
        channel_path = os.path.join(CHANNELS_DIR, f"{channel_id}.json")
        async with aiofiles.open(channel_path, 'w') as f:
            await f.write(json.dumps(channel, indent=2))
        
        return True
    
    @staticmethod
    async def delete_channel(channel_id: str, user_id: str) -> bool:
        """Delete channel (only owner can delete)"""
        channel = await ChannelStorage.get_channel(channel_id)
        if not channel or channel['owner_id'] != user_id:
            return False
        
        channel_path = os.path.join(CHANNELS_DIR, f"{channel_id}.json")
        os.remove(channel_path)
        
        await ChannelStorage.log_to_gondra(f"CHANNEL_DELETED: {channel_id} by {user_id}")
        return True
    
    @staticmethod
    async def get_user_channels(user_id: str) -> List[Dict]:
        """Get all channels owned by user"""
        channels = []
        
        for filename in os.listdir(CHANNELS_DIR):
            if filename.endswith('.json'):
                channel_path = os.path.join(CHANNELS_DIR, filename)
                async with aiofiles.open(channel_path, 'r') as f:
                    content = await f.read()
                    channel = json.loads(content)
                    if channel['owner_id'] == user_id:
                        channels.append(channel)
        
        return sorted(channels, key=lambda x: x['created_at'], reverse=True)
    
    @staticmethod
    async def log_to_gondra(message: str):
        """Log all activities to Gondra.txt for government safety"""
        timestamp = datetime.utcnow().isoformat()
        log_entry = f"[{timestamp}] {message}\n"
        
        async with aiofiles.open(GONDRA_LOG, 'a') as f:
            await f.write(log_entry)


# Cloudflare R2 Storage Integration (1TB free per user)
class R2Storage:
    """
    Cloudflare R2 Storage - 10GB free, then pay-as-you-go
    Each user gets their own bucket for 1TB storage
    """
    
    def __init__(self, account_id: str, access_key: str, secret_key: str):
        self.account_id = account_id
        self.access_key = access_key
        self.secret_key = secret_key
        self.endpoint = f"https://{account_id}.r2.cloudflarestorage.com"
    
    async def upload_file(self, user_id: str, file_data: bytes, filename: str) -> str:
        """Upload file to user's R2 bucket"""
        import boto3
        
        # Create S3 client for R2
        s3 = boto3.client(
            's3',
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key
        )
        
        bucket_name = f"bondunity-user-{user_id}"
        key = f"{datetime.utcnow().strftime('%Y/%m/%d')}/{filename}"
        
        # Upload file
        s3.put_object(
            Bucket=bucket_name,
            Key=key,
            Body=file_data
        )
        
        # Log to Gondra
        await ChannelStorage.log_to_gondra(f"FILE_UPLOADED: {user_id} - {filename} ({len(file_data)} bytes)")
        
        return f"{self.endpoint}/{bucket_name}/{key}"
    
    async def get_file(self, user_id: str, file_key: str) -> bytes:
        """Get file from user's R2 bucket"""
        import boto3
        
        s3 = boto3.client(
            's3',
            endpoint_url=self.endpoint,
            aws_access_key_id=self.access_key,
            aws_secret_access_key=self.secret_key
        )
        
        bucket_name = f"bondunity-user-{user_id}"
        
        response = s3.get_object(Bucket=bucket_name, Key=file_key)
        return response['Body'].read()


# Message logging for Gondra.txt
async def log_message_to_gondra(sender_id: str, receiver_id: str, message: str):
    """Log all messages to Gondra.txt for government safety"""
    timestamp = datetime.utcnow().isoformat()
    log_entry = f"[{timestamp}] MESSAGE: {sender_id} -> {receiver_id}: {message}\n"
    
    async with aiofiles.open(GONDRA_LOG, 'a') as f:
        await f.write(log_entry)
