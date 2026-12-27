# Rank Config
# Josh White
# Last Edited: 12/27/2026
# Purpose: Holds the clan ranks, what each one requires, and the order of the PVM ladder.

from __future__ import annotations
from typing import TypedDict, Literal, List, Dict, Optional

# --- Types ---
RequirementGroupType = Literal["all", "choose_k_of_n"]

class RequirementGroup(TypedDict, total=False):
    type: RequirementGroupType                  # "all" or "choose_k_of_n"
    k: int                                      # required if type == "choose_k_of_n"
    items: List[str]                            # requirement item labels

class RankDef(TypedDict, total=False):
    name: str
    family: Literal["PVM", "Social"]
    prereqs: List[str]                          # role names required (usually previous PVM)
    requirements: List[RequirementGroup]

# ---------- PVM ladder order ----------
PVM_ORDER: List[str] = [
    "Senator", "Monarch", "TzTok", "Infantry", "Myth",
    "Armadylean", "Goblin", "TzKal", "Skulled", "Beast"
]

# ---------- Rank definitions ----------
RANKS: Dict[str, RankDef] = {
    # ----- PVM -----
    "Senator": {
        "name": "Senator",
        "family": "PVM",
        "prereqs": [],
        "requirements": [
            {"type": "all", "items": [
                "Barrows Gloves", "Slayer Helm", "Mage Arena Cape", "Dragon Defender"
            ]}
        ],
    },
    "Monarch": {
        "name": "Monarch", "family": "PVM", "prereqs": ["Senator"],
        "requirements": [
            {"type": "choose_k_of_n", "k": 3, "items": [
                "100 Moons KC", "200 GWD KC", "100 Zulrah KC", "Piety",
                "100 Muspah KC", "Mage Arena 2 Cape"
            ]}
        ],
    },
    "TzTok": {
        "name": "TzTok", "family": "PVM", "prereqs": ["Monarch"],
        "requirements": [
            {"type": "all", "items": ["Fire Cape"]},
            {"type": "choose_k_of_n", "k": 3, "items": [
                "Ava's Assembler", "Torso or BCP/Blood Moon", "300 GG KC",
                "Medium Combat Achievements", "50 Nightmare KC", "300 GWD KC"
            ]},
        ],
    },
    "Infantry": {
        "name": "Infantry", "family": "PVM", "prereqs": ["TzTok"],
        "requirements": [
            {"type": "all", "items": ["50 CoX KC", "50 ToA KC"]},
            {"type": "choose_k_of_n", "k": 3, "items": [
                "100 Nightmare KC", "100 Gauntlet KC", "500 GWD KC",
                "300 Zulrah KC", "100 Hydra KC", "Hard Combat Achievements"
            ]},
        ],
    },
    "Myth": {
        "name": "Myth", "family": "PVM", "prereqs": ["Infantry"],
        "requirements": [
            {"type": "all", "items": ["75 ToB KC", "150 ToA/CoX KC (combined)"]},
            {"type": "choose_k_of_n", "k": 3, "items": [
                "Elite Combat Achievements", "100 ToA Expert KC", "200 CG KC",
                "25 PNM KC", "200 Nightmare KC", "300 DT2 Boss KC (min 50 each)"
            ]},
        ],
    },
    "Armadylean": {
        "name": "Armadylean", "family": "PVM", "prereqs": ["Myth"],
        "requirements": [
            {"type": "choose_k_of_n", "k": 3, "items": [
                "150 ToB KC", "250 CoX KC", "Masori Crafting Kit",
                "Sub 30 min Fight Cave", "250 ToA Expert KC", "50 PNM KC"
            ]},
        ],
    },
    "Goblin": {
        "name": "Goblin", "family": "PVM", "prereqs": ["Armadylean"],
        "requirements": [
            {"type": "choose_k_of_n", "k": 3, "items": [
                "Menaphite Ornament Kit", "25 HMT KC", "25 CM KC",
                "Master Speed Time 5-man CoX", "350 CoX KC", "300 ToB KC"
            ]},
        ],
    },
    "TzKal": {
        "name": "TzKal", "family": "PVM", "prereqs": ["Goblin"],
        "requirements": [
            {"type": "all", "items": ["Infernal Cape"]},
            {"type": "choose_k_of_n", "k": 3, "items": [
                "Fang Kit", "50 HMT KC", "75 CM KC",
                "Master Speed Time 3-man CoX", "Master Speed Time 5-man ToB",
                "300 ToA Expert KC"
            ]},
        ],
    },
    "Skulled": {
        "name": "Skulled", "family": "PVM", "prereqs": ["TzKal"],
        "requirements": [
            {"type": "all", "items": ["Quiver"]},
            {"type": "choose_k_of_n", "k": 4, "items": [
                "5 Zuk KC", "Master Combat Achievements",
                "GM CoX 3- or 5-man Speed Time", "10 Sol KC", "125 HMT KC",
                "150 CM KC", "Wave 8 Doom Clear"
            ]},
        ],
    },
    "Beast": {
        "name": "Beast", "family": "PVM", "prereqs": ["Skulled"],
        "requirements": [
            {"type": "choose_k_of_n", "k": 4, "items": [
                "Blood Torva", "Radiant Oathplate", "6 Jad Challenge",
                "24 min or less Colo time", "Sub 65 min Inferno",
                "Sub 7:15 Wave 8 Doom"
            ]},
            # Or Grandmaster CAs as alternative:
            # Representing "or GM CAs" is a policy choice;
            # simplest is let admins accept GM CA proof and click Approve.
        ],
    },

    # ----- Social (non-PVM) -----
    "OG":              {"name": "OG", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["OG member of OSC before it was a clan"]}]},
    "Clog Adept":      {"name": "Clog Adept", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["> 500 Collection Logs"]}]},
    "Clog Expert":     {"name": "Clog Expert", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["> 750 Collection Logs"]}]},
    "Clog Master":     {"name": "Clog Master", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["> 1000 Collection Logs"]}]},
    "Maximus":         {"name": "Maximus", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["Max Total Level"]}]},
    "Ironman":         {"name": "Ironman", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["Ironman Account"]}]},
    "HC Ironman":      {"name": "HC Ironman", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["Hardcore Ironman Account"]}]},
    "Ultimate Ironman":{"name": "Ultimate Ironman", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["Ultimate Ironman Account"]}]},
    "Trusted Member":  {"name": "Trusted Member", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["Admin/Deputy super-majority vote"]}]},
    "Alt Account":     {"name": "Alt Account", "family": "Social", "prereqs": [], "requirements": [{"type": "all", "items": ["OSC member alt account"]}]},
}

# Function: is_pvm
# Purpose: The purpose of this function is to check if a rank is a PVM rank.
# Inputs: rank
# Outputs: True or False
def is_pvm(rank: str) -> bool:
    return RANKS.get(rank, {}).get("family") == "PVM"

# Function: previous_pvm_rank
# Purpose: The purpose of this function is to find the PVM rank right below this one.
# Inputs: target
# Outputs: The rank name, or None if it's the first one
def previous_pvm_rank(target: str) -> Optional[str]:
    if target not in PVM_ORDER: return None
    idx = PVM_ORDER.index(target)
    return PVM_ORDER[idx-1] if idx > 0 else None

# Function: next_pvm_rank
# Purpose: The purpose of this function is to find the PVM rank right above this one.
# Inputs: current
# Outputs: The rank name, or None if it's the top one
def next_pvm_rank(current: Optional[str]) -> Optional[str]:
    if current is None: return PVM_ORDER[0]
    if current not in PVM_ORDER: return PVM_ORDER[0]
    idx = PVM_ORDER.index(current)
    return PVM_ORDER[idx+1] if idx + 1 < len(PVM_ORDER) else None
