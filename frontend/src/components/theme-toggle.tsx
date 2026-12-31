"use client";

import { Moon, Sun } from "lucide-react";
import { useEffect, useState } from "react";

type Theme = "light" | "dark";

export function ThemeToggle() {
  const [theme, setTheme] = useState<Theme>("light");
  const [storageNotice, setStorageNotice] = useState("");

  useEffect(() => {
    let savedTheme: string | null = null;
    try {
      savedTheme = window.localStorage.getItem("gammahive-theme");
    } catch {
      setStorageNotice("Theme preference cannot be read in this browser.");
    }
    const systemTheme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    const nextTheme = savedTheme === "dark" || savedTheme === "light"
      ? savedTheme
      : systemTheme;
    document.documentElement.dataset.theme = nextTheme;
    document.documentElement.style.colorScheme = nextTheme;
    setTheme(nextTheme);
  }, []);

  function toggleTheme() {
    const nextTheme = theme === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = nextTheme;
    document.documentElement.style.colorScheme = nextTheme;
    setTheme(nextTheme);
    setStorageNotice("");
    try {
      window.localStorage.setItem("gammahive-theme", nextTheme);
    } catch {
      setStorageNotice("Theme changed for this session, but could not be saved.");
    }
  }

  return (
    <div className="theme-control">
      <button
        aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
        aria-pressed={theme === "dark"}
        className="theme-toggle"
        onClick={toggleTheme}
        title={`Switch to ${theme === "dark" ? "light" : "dark"} mode`}
        type="button"
      >
        <span className="theme-toggle-track">
          <span className="theme-toggle-thumb">
            {theme === "dark" ? <Moon size={14} /> : <Sun size={14} />}
          </span>
        </span>
        <span className="theme-toggle-label">{theme === "dark" ? "Dark" : "Light"}</span>
      </button>
      {storageNotice && <span aria-live="polite" className="visually-hidden">{storageNotice}</span>}
    </div>
  );
}
