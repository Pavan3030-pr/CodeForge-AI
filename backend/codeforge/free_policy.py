"""Strict zero-price hosted inference policy shared by runtime and preflight."""
import re

FREE_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

def free_model(model):
    return isinstance(model,str) and re.fullmatch(r"[a-z0-9][a-z0-9._-]{0,63}/[a-z0-9][a-z0-9._-]{0,119}:free",model) is not None

def validate_free_route(endpoint,model):
    if endpoint != FREE_ENDPOINT:
        raise ValueError("Provider must use the approved HTTPS OpenRouter endpoint")
    if not free_model(model):
        raise ValueError("Provider must use an explicit named :free model")
