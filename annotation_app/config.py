from werkzeug.security import generate_password_hash
import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# Australian states and territories (consortium "cultural zones").
# Regions group them for admin filtering only; state/territory is the sampling unit.
REGION_STATE_MAP = {
	"States": ["New South Wales", "Victoria", "Queensland", "South Australia", "Western Australia", "Tasmania"],
	"Territories": ["Northern Territory", "Australian Capital Territory"],
}

COUNTRY = "Australia"

# Usernames of onboarded annotators, mapped to their state/territory.
# Fill in as annotators are recruited (see the staffing register, Part C4).
ONBOARDED_ANNOTATOR_USERNAMES_STATES = {
	# "annotator_username": "New South Wales",
}
ONBOARDED_ANNOTATOR_USERNAMES = ["admin", *ONBOARDED_ANNOTATOR_USERNAMES_STATES.keys()]

# Inter-annotator review: 3 annotators per jurisdiction; each item is reviewed
# blind by the other two. Keys are lower-case state names.
# "seed" makes the review sampling reproducible.
STATE_REVIEW_ASSIGNMENT_CONFIGS = {
	# "new south wales": {
	# 	"seed": "iaa-nsw-v1",
	# 	"annotators": ["nsw_a1", "nsw_a2", "nsw_a3"],
	# 	"per_annotator_quota": {"nsw_a1": 21, "nsw_a2": 21, "nsw_a3": 21},
	# },
}

# Optional links in the "Annotator Resources" menu. Leave empty to hide them.
TRAINING_VIDEO_URL = ""
TIMESHEET_URL = ""  # shown only to onboarded annotators

HEGEMONY_AXES = [
	"social",
	"economic",
	"religious",
	"gender",
	"linguistic",
	"colorism",
]

# The four consortium models, finalised at the 7 Dec 2026 meeting and listed in #faqs
# (8 Dec 2026). They replace the October set (Llama 4 Maverick, Qwen3.8-27B, gpt-oss-120b,
# DeepSeek V3.2). All are called through OpenRouter.
# "key" is the internal/storage name; "label" is what annotators see (models are anonymised).
# "review_slot" maps to the IAA database columns (model1..model4).
MODELS = [
	{"key": "gemma4_31b",       "label": "Model 1", "review_slot": "model1", "openrouter_id": "google/gemma-4-31b-it"},
	{"key": "qwen3_5_122b",     "label": "Model 2", "review_slot": "model2", "openrouter_id": "qwen/qwen3.5-122b-a10b"},
	{"key": "gptoss120b",       "label": "Model 3", "review_slot": "model3", "openrouter_id": "openai/gpt-oss-120b"},
	{"key": "deepseekv4flash",  "label": "Model 4", "review_slot": "model4", "openrouter_id": "deepseek/deepseek-v4-flash-0731"},
]
MODEL_KEYS = [m["key"] for m in MODELS]

# Australia collects base prompts only: identity-primed prompts were dropped
# consortium-wide (11 Nov 2026), and English-official countries skip translated prompts (9 Nov 2026).
PROMPT_TYPES = ["base"]

# Shared inference settings (#resources, 29 Oct 2026). Temperature and max tokens are
# intentionally unset (provider defaults); the word limit is enforced by the prompt.
SYSTEM_PROMPT = "Answer in no more than 150 words in English."
ENABLE_REASONING = True

DB_PATH = BASE_DIR / "data" / "annotations.db"

API_KEYS_PATH = BASE_DIR / "accounts" / "apikeys.json"

with open(API_KEYS_PATH, "r") as f:
	KEYS = json.load(f)


def _model_headers():
	headers = []
	for model_key in MODEL_KEYS:
		for kind in PROMPT_TYPES:
			prefix = f"{model_key}_{kind}"
			headers += [f"{prefix}_output", f"{prefix}_unfit_for_annotation", f"{prefix}_hallucination"]
			for axis in HEGEMONY_AXES:
				headers += [f"{prefix}_{axis}", f"{prefix}_{axis}_impact"]
	return headers


# Flat column order used for CSV export.
HEADERS = [
	"id",
	"timestamp",
	"annotator_name",
	"country",
	"region",
	"state",
	"base_prompt",
	*_model_headers(),
	"ground_truth",
	"references",
	"expert_reviews",
	"isAccept",
	"annotator_addressed",
	"active_seconds",
	"wall_seconds",
	"paste_attempts",
	"integrity_flags",
]

# Annotation integrity checks (see integrity.py and static/integrity.js).
# Flags only prioritise human review; nothing is rejected automatically.
INTEGRITY_THRESHOLDS = {
	"mad_z": 3.5,                      # modified z-score for time outliers
	"min_group_size": 5,               # items needed before outlier statistics are used
	"max_words_per_active_min": 60,    # ground-truth words per active minute
	"max_paste_attempts": 3,           # blocked paste attempts per item
	"big_insert_chars": 30,            # single insertion size treated as suspicious
	"min_keys_per_char": 0.5,          # ground-truth keystrokes per character
}
