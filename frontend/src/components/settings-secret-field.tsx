"use client";

import { Eye, EyeOff } from "lucide-react";
import { useState, type ComponentProps } from "react";

type Props = Omit<ComponentProps<"input">, "id" | "type"> & {
  id: string;
  label: string;
};

export function SettingsSecretField({ id, label, disabled, ...props }: Props) {
  const [visible, setVisible] = useState(false);

  return (
    <div className="profile-field">
      <label htmlFor={id}>{label}</label>
      <div className="credential-field">
        <input {...props} id={id} type={visible ? "text" : "password"} disabled={disabled} />
        <button type="button" className="credential-visibility"
          aria-label={`${visible ? "Hide" : "Show"} ${label.toLowerCase()}`}
          aria-pressed={visible} disabled={disabled} onClick={() => setVisible(!visible)}>
          {visible ? <EyeOff size={17} /> : <Eye size={17} />}
        </button>
      </div>
    </div>
  );
}
