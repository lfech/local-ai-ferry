"""The four recipes of Luntu M0: a few essential settings, sensible defaults, everything else one click away."""

# RUI-12
RECIPES = [
    {"id": "sft-lora", "command": "sft", "title": "Fine-tuning (SFT, LoRA)",
     "description": "Teach a chat model your answers by training small adapter layers. Fast and light on memory.",
     "method": "lora", "global_batch": 16,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "num_train_epochs": 3, "learning_rate": 1e-4, "max_length": 2048,
                  "global_batch_size": 16, "lora_rank": 8, "lora_alpha": 32, "target_modules": ["all-linear"],
                  "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"id": "sft-full", "command": "sft", "title": "Fine-tuning (SFT, full)",
     "description": "Train every weight of a chat model. Needs several times the memory of LoRA.",
     "method": "full", "global_batch": 16,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "save_steps"],
     "defaults": {"tuner_type": "full", "num_train_epochs": 2, "learning_rate": 1e-5, "max_length": 2048,
                  "global_batch_size": 16, "save_steps": 100, "warmup_ratio": 0.05, "split_dataset_ratio": 0.05}},
    {"id": "pt-lora", "command": "pt", "title": "Continued pre-training (LoRA)",
     "description": "Let a model read your documents (plain text rows) with small adapter layers.",
     "method": "lora", "global_batch": 32,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "lora_rank"],
     "defaults": {"tuner_type": "lora", "num_train_epochs": 1, "learning_rate": 1e-4, "max_length": 2048,
                  "global_batch_size": 32, "lora_rank": 16, "lora_alpha": 32, "target_modules": ["all-linear"],
                  "warmup_ratio": 0.03, "split_dataset_ratio": 0.02}},
    {"id": "pt-full", "command": "pt", "title": "Continued pre-training (full)",
     "description": "Continue training every weight on your documents. Needs the most memory.",
     "method": "full", "global_batch": 32,
     "essentials": ["num_train_epochs", "learning_rate", "max_length", "global_batch_size", "save_steps"],
     "defaults": {"tuner_type": "full", "num_train_epochs": 1, "learning_rate": 1e-5, "max_length": 2048,
                  "global_batch_size": 32, "save_steps": 100, "warmup_ratio": 0.03, "split_dataset_ratio": 0.02}},
]
LABELS = {"num_train_epochs": "Epochs", "learning_rate": "Learning rate", "max_length": "Max length",
          "global_batch_size": "Global batch", "lora_rank": "LoRA rank", "save_steps": "Save every N steps"}
# The arguments that every training run gets, whatever the recipe says: results land directly in the run folder, and no
# integration reports anywhere.
FIXED = {"add_version": False, "report_to": ["none"], "logging_steps": 5, "save_steps": 100, "eval_steps": 100,
         "save_total_limit": 2, "seed": 42,
         "gradient_checkpointing": True}
# Luntu-level settings that are no MS-SWIFT arguments.
LUNTU_SETTINGS = ("global_batch_size",)


def get(recipe_id: str) -> dict | None:
    return next((recipe for recipe in RECIPES if recipe["id"] == recipe_id), None)


def public(recipe: dict) -> dict:
    """The recipe as GET /api/recipes shows it."""
    return {"id": recipe["id"], "command": recipe["command"], "title": recipe["title"],
            "description": recipe["description"],
            "essentials": [{"name": name, "label": LABELS[name]} for name in recipe["essentials"]],
            "defaults": recipe["defaults"]}
