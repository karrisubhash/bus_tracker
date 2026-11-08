from django.urls import path

from .consumers import LiveConsumer

websocket_urlpatterns = [
    path("ws/live/", LiveConsumer.as_asgi()),
    path("ws/bus/", LiveConsumer.as_asgi()),  # legacy path
]
