"use client";

import { useEffect, useState } from "react";
import { HOTKEY_ACTIONS, eventToCombo, formatCombo } from "@/lib/hotkeys";

type Props = {
  bindings: Record<string, string>;
  onClose: () => void;
  onSave: (bindings: Record<string, string>) => Promise<void>;
};

export function HotkeyDialog({ bindings, onClose, onSave }: Props) {
  const [draft, setDraft] = useState(bindings);
  const [listening, setListening] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!listening) return;
    function onKey(event: KeyboardEvent) {
      event.preventDefault();
      event.stopPropagation();
      const combo = eventToCombo(event);
      if (!combo) return;
      setDraft((current) => ({ ...current, [listening as string]: combo }));
      setListening(null);
    }
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [listening]);

  async function save() {
    const seen = new Map<string, string>();
    for (const [action, combo] of Object.entries(draft)) {
      const previous = seen.get(combo);
      if (previous) {
        setError(`${formatCombo(combo)} 同时给了两个动作`);
        return;
      }
      seen.set(combo, action);
    }
    setError("");
    await onSave(draft);
  }

  return (
    <div className="modal-back" onClick={onClose}>
      <div className="modal" onClick={(event) => event.stopPropagation()}>
        <h2>快捷键方案</h2>
        <p className="muted">点右侧按钮后按下新按键。保存后写进资料库，下次打开还在。</p>
        <div className="hotkey-list">
          {HOTKEY_ACTIONS.map((action) => (
            <div className="hotkey-row" key={action.id}>
              <span>{action.label}</span>
              <button className={listening === action.id ? "primary small" : "small"} onClick={() => setListening(action.id)}>
                {listening === action.id ? "请按键…" : formatCombo(draft[action.id] || "")}
              </button>
            </div>
          ))}
        </div>
        {error && <div className="banner error">{error}</div>}
        <div className="row" style={{ marginTop: 12 }}>
          <button className="primary" onClick={() => void save()}>保存方案</button>
          <button onClick={onClose}>关闭</button>
        </div>
      </div>
    </div>
  );
}
