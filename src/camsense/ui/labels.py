"""Words and symbols for each state, shared by the video overlay and the side panel."""

from __future__ import annotations

from ..core import PersonState

ALERTNESS = {"awake": "👀 Awake", "drowsy": "🥱 Drowsy", "asleep": "😴 Asleep"}
PHONE = {"none": "No phone", "holding": "📱 Holding a phone", "using": "📱 Using the phone", "call": "📞 On a call"}
POSTURE = {"standing": "🧍 Standing", "sitting": "🪑 Sitting", "lying": "🛌 Lying down"}


def chips(state: PersonState) -> list[tuple[str, str]]:
    """The short labels drawn over the video, most important first: (text, kind)."""
    out: list[tuple[str, str]] = []
    if state.alertness in ("asleep", "drowsy"):
        out.append((ALERTNESS[state.alertness], "warn"))
    if state.phone != "none":
        out.append((PHONE[state.phone], "phone"))
    if state.hand_raised:
        out.append(("✋ Hand up", "hand"))
    if state.posture:
        out.append((POSTURE[state.posture], "plain"))
    return out
