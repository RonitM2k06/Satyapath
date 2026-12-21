"""One-time setup (needs internet): cache the CLIP ViT-B-32 (OpenAI) weights that the optional CLIP step of Module A uses.

Download only: this does NOT import torch or build the model, so it needs little RAM.
Usage: python scripts/download_models.py
"""
from huggingface_hub import hf_hub_download

REPO = "timm/vit_base_patch32_clip_224.openai"
for name in ("open_clip_config.json", "open_clip_model.safetensors"):
    print("cached:", hf_hub_download(REPO, name))
