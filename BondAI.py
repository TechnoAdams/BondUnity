"""
Bond AI - Local NLP Assistant
Powered by TinyLlama-style local processing

This module provides local NLP capabilities for BondUnity without external APIs.
It includes safety filters and helpful responses for the BondUnity platform.
"""

import re
import random
import json
from typing import Optional, Dict, List


class BondAI:
    """
    Local AI Assistant for BondUnity
    Uses pattern matching and local processing for responses
    """

    def __init__(self):
        self.name = "Bond AI"
        self.version = "1.0.0"
        self.model = "Local NLP (TinyLlama-style)"

        # Safety patterns - harmful content to block
        self.blocked_patterns = [
            r"hack",
            r"phishing",
            r"malware",
            r"virus",
            r"exploit",
            r"ddos",
            r"password.*steal",
            r"bypass.*security",
            r"crack.*software",
            r"illegal.*activity",
            r"drug.*make",
            r"weapon.*create",
            r"bomb.*make",
            r"terrorist",
            r"fraud",
            r"scam",
        ]

        # Response patterns for BondUnity features
        self.responses = {
            "project": [
                "To create a new project, go to Files tab and click '+ New Project'. Name your project and start uploading files!",
                "Projects let you organize your files. Go to Files > New Project to create one.",
            ],
            "upload": [
                "You can upload files by going to the Upload section. Drag and drop or click to browse. Files are stored permanently!",
                "Upload files via the Upload tab - just drag and drop or click to select.",
            ],
            "host": [
                "To host your project, open a project in Files and click 'Send Caller' for a unique URL. Or use Host Platform for custom domains.",
                "Generate a hosting URL from your project using the Send Caller button.",
            ],
            "chat": [
                "Chat with friends in the Chat section - send messages, make voice and video calls!",
                "Use the Chat feature to connect with your supporters and friends.",
            ],
            "code": [
                "BondUnity has a built-in code editor! Open any code file and it will open in the editor.",
                "You can edit code files directly in BondUnity. Just open a .js, .html, .css, or .py file.",
            ],
            "help": [
                "I can help you with: Projects, Uploads, Hosting, Chat, Code editing, and general questions about BondUnity.",
                "Ask me about creating projects, uploading files, hosting websites, or using the chat system!",
            ],
            "about": [
                "BondUnity is your all-in-one workspace with cloud storage, web hosting, real-time chat, and video calls.",
                "BondUnity combines file storage, web hosting, chat, and video calling in one platform.",
            ],
        }

    def is_safe(self, query: str) -> bool:
        """Check if query is safe (no harmful content)"""
        query_lower = query.lower()
        for pattern in self.blocked_patterns:
            if re.search(pattern, query_lower, re.IGNORECASE):
                return False
        return True

    def process(self, query: str) -> str:
        """
        Process user query and return appropriate response
        """
        # Safety check
        if not self.is_safe(query):
            return (
                "I can't help with that request. "
                "Bond AI is designed to assist with legitimate, legal, and ethical tasks only. "
                "If you need help with something constructive, I'm happy to assist!"
            )

        query_lower = query.lower()

        # Project-related queries
        if any(
            word in query_lower for word in ["create project", "new project", "project"]
        ):
            return random.choice(self.responses["project"])

        # Upload-related queries
        if any(word in query_lower for word in ["upload", "file", "upload file"]):
            return random.choice(self.responses["upload"])

        # Hosting-related queries
        if any(
            word in query_lower
            for word in ["host", "deploy", "url", "website", "domain"]
        ):
            return random.choice(self.responses["host"])

        # Chat-related queries
        if any(
            word in query_lower
            for word in ["chat", "message", "call", "video", "voice"]
        ):
            return random.choice(self.responses["chat"])

        # Code-related queries
        if any(
            word in query_lower
            for word in ["code", "javascript", "html", "css", "python", "programming"]
        ):
            return random.choice(self.responses["code"])

        # Help queries
        if any(
            word in query_lower for word in ["help", "what can you do", "capabilities"]
        ):
            return random.choice(self.responses["help"])

        # About queries
        if any(
            word in query_lower for word in ["what is", "about", "explain", "bondunity"]
        ):
            return random.choice(self.responses["about"])

        # Default response
        return (
            f"I understand you're asking about '{query}'. "
            f"I'm Bond AI, here to help you navigate BondUnity. "
            f"Try asking about projects, uploads, hosting, coding, or chat!"
        )

    def get_status(self) -> Dict:
        """Return AI status information"""
        return {
            "name": self.name,
            "version": self.version,
            "model": self.model,
            "status": "online",
            "capabilities": [
                "Project management help",
                "File upload assistance",
                "Web hosting guidance",
                "Chat feature support",
                "Code editing help",
                "General navigation",
            ],
        }


# FastAPI endpoint for Bond AI
def create_ai_routes(app):
    """Add AI routes to FastAPI app"""
    from fastapi import APIRouter

    router = APIRouter(prefix="/api/ai", tags=["AI"])
    ai = BondAI()

    @router.post("/chat")
    async def chat(message: dict):
        """Process AI chat message"""
        query = message.get("message", "")
        response = ai.process(query)
        return {"response": response, "ai": ai.get_status()}

    @router.get("/status")
    async def status():
        """Get AI status"""
        return ai.get_status()

    app.include_router(router)
    return router


if __name__ == "__main__":
    # Test the AI
    ai = BondAI()
    print(f"Bond AI v{ai.version} initialized")
    print(f"Model: {ai.model}")
    print()

    # Test queries
    test_queries = [
        "How do I create a project?",
        "How to upload files?",
        "Help me host a website",
        "Tell me about chat",
    ]

    for q in test_queries:
        print(f"Q: {q}")
        print(f"A: {ai.process(q)}")
        print()
