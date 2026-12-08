DEFAULT_HOTKEYS = {
    "save": "ctrl+s",
    "prev": "arrowleft",
    "next": "arrowright",
    "delete": "delete",
    "accept_ai": "enter",
    "tool_rect": "r",
    "tool_polygon": "g",
    "tool_circle": "c",
    "tool_line": "l",
    "tool_point": "p",
    "zoom_in": "equal",
    "zoom_out": "minus",
    "zoom_reset": "0",
    "batch_ai": "b",
    "class_1": "1",
    "class_2": "2",
    "class_3": "3",
    "class_4": "4",
    "class_5": "5",
    "class_6": "6",
    "class_7": "7",
    "class_8": "8",
    "class_9": "9",
}


def merge_hotkeys(saved: dict | None) -> dict[str, str]:
    merged = dict(DEFAULT_HOTKEYS)
    for key, value in (saved or {}).items():
        if key in DEFAULT_HOTKEYS and isinstance(value, str) and value.strip():
            merged[key] = value.strip().lower()
    return merged
