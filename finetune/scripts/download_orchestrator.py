"""Download orchestrator v2 models from Hugging Face Hub."""

from huggingface_hub import snapshot_download
from pathlib import Path

MODELS_DIR = Path(__file__).parent.parent / "models"
MODELS_DIR.mkdir(exist_ok=True)

# Merged model for inference/fine-tuning
print("Downloading merged model...")
merged_model_path = snapshot_download(
    repo_id="liamnguci11/qwen3.5-4b-orchestrator-v2-merged",
    local_dir=MODELS_DIR / "qwen3.5-4b-orchestrator-v2-merged",
    local_dir_use_symlinks=False,
)
print(f"✓ Merged model saved to: {merged_model_path}")

# GGUF model for local inference (optional, smaller quantized version)
print("\nDownloading GGUF model...")
gguf_model_path = snapshot_download(
    repo_id="liamnguci11/qwen3.5-4b-orchestrator-v2-gguf",
    local_dir=MODELS_DIR / "qwen3.5-4b-orchestrator-v2-gguf",
    local_dir_use_symlinks=False,
)
print(f"✓ GGUF model saved to: {gguf_model_path}")

print("\n" + "="*60)
print("All models downloaded successfully!")
print(f"\nModels directory: {MODELS_DIR}")
print("\nAvailable models:")
for model_dir in MODELS_DIR.iterdir():
    if model_dir.is_dir():
        size_mb = sum(f.stat().st_size for f in model_dir.rglob("*") if f.is_file()) / (1024**2)
        print(f"  • {model_dir.name} ({size_mb:.1f} MB)")
