"""ASGI entry point for configured deployments."""
from . import factory

app = factory.create_app()
