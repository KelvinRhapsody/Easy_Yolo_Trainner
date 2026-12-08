export const HOTKEY_ACTIONS: { id: string; label: string }[] = [
  { id: "save", label: "保存并纳入" },
  { id: "prev", label: "上一张" },
  { id: "next", label: "下一张" },
  { id: "delete", label: "删除选中" },
  { id: "accept_ai", label: "把本图 AI 虚线改成实线" },
  { id: "tool_rect", label: "矩形" },
  { id: "tool_polygon", label: "多边形" },
  { id: "tool_circle", label: "圆形" },
  { id: "tool_line", label: "线段" },
  { id: "tool_point", label: "点" },
  { id: "zoom_in", label: "放大" },
  { id: "zoom_out", label: "缩小" },
  { id: "zoom_reset", label: "重置缩放" },
  { id: "batch_ai", label: "批量 AI 标注" },
  { id: "class_1", label: "类别 1" },
  { id: "class_2", label: "类别 2" },
  { id: "class_3", label: "类别 3" },
  { id: "class_4", label: "类别 4" },
  { id: "class_5", label: "类别 5" },
  { id: "class_6", label: "类别 6" },
  { id: "class_7", label: "类别 7" },
  { id: "class_8", label: "类别 8" },
  { id: "class_9", label: "类别 9" },
];

export const DEFAULT_HOTKEYS: Record<string, string> = {
  save: "ctrl+s",
  prev: "arrowleft",
  next: "arrowright",
  delete: "delete",
  accept_ai: "enter",
  tool_rect: "r",
  tool_polygon: "g",
  tool_circle: "c",
  tool_line: "l",
  tool_point: "p",
  zoom_in: "equal",
  zoom_out: "minus",
  zoom_reset: "0",
  batch_ai: "b",
  class_1: "1",
  class_2: "2",
  class_3: "3",
  class_4: "4",
  class_5: "5",
  class_6: "6",
  class_7: "7",
  class_8: "8",
  class_9: "9",
};

const LABELS: Record<string, string> = {
  arrowleft: "←",
  arrowright: "→",
  arrowup: "↑",
  arrowdown: "↓",
  delete: "Delete",
  backspace: "Backspace",
  enter: "Enter",
  equal: "=",
  minus: "-",
  escape: "Esc",
};

export function eventToCombo(event: KeyboardEvent): string {
  const code = event.code;
  if (
    code === "ControlLeft" ||
    code === "ControlRight" ||
    code === "ShiftLeft" ||
    code === "ShiftRight" ||
    code === "AltLeft" ||
    code === "AltRight" ||
    code === "MetaLeft" ||
    code === "MetaRight"
  ) {
    return "";
  }
  let key = code.toLowerCase();
  if (code.startsWith("Key")) key = code.slice(3).toLowerCase();
  else if (code.startsWith("Digit")) key = code.slice(5);
  const parts: string[] = [];
  if (event.ctrlKey || event.metaKey) parts.push("ctrl");
  if (event.altKey) parts.push("alt");
  if (event.shiftKey) parts.push("shift");
  parts.push(key);
  return parts.join("+");
}

export function formatCombo(combo: string): string {
  return combo
    .split("+")
    .map((part) => LABELS[part] || (part.length === 1 ? part.toUpperCase() : part))
    .join("+");
}

export function actionForCombo(combo: string, bindings: Record<string, string>): string | null {
  const found = Object.entries(bindings).find(([, value]) => value === combo);
  return found ? found[0] : null;
}
