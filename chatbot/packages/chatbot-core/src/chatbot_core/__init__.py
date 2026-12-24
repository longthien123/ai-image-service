"""chatbot-core: reusable safety and grounding layers for document + legal Q&A chatbots."""

from .config import AppConfig, load_config
from .contracts import ChatResponse, ResponseStatus, Route
from .factory import build_pipeline, ingest
from .pipeline import ChatPipeline

__all__ = ["AppConfig", "ChatPipeline", "ChatResponse", "ResponseStatus", "Route", "build_pipeline", "ingest", "load_config"]
__version__ = "0.1.0"
