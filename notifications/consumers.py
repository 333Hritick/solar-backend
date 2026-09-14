# notifications/consumers.py
import json
from channels.generic.websocket import AsyncWebsocketConsumer

class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        # Join the notifications group
        await self.channel_layer.group_add("notifications", self.channel_name)
        await self.accept()
        # ❌ Removed the test message send

    async def disconnect(self, close_code):
        # Leave the group when disconnected
        await self.channel_layer.group_discard("notifications", self.channel_name)

    async def new_notification(self, event):
        print("Consumer received broadcast:", event)
        # Forward broadcasted events to the WebSocket client
        await self.send(text_data=json.dumps(event))
