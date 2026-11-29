import type { Config } from "tailwindcss";

const config: Config = {
  content: ["./src/**/*.{js,ts,jsx,tsx,mdx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ["var(--font-sans)", "system-ui", "-apple-system", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "SFMono-Regular", "monospace"],
      },
      colors: {
        canvas: "var(--bg-canvas)",
        surface: "var(--bg-surface)",
        well: "var(--bg-well)",
        ink: {
          DEFAULT: "var(--ink-primary)",
          secondary: "var(--ink-secondary)",
          muted: "var(--ink-muted)",
        },
        line: {
          DEFAULT: "var(--border-subtle)",
          strong: "var(--border-strong)",
        },
        emerald: {
          signal: "var(--emerald-signal)",
          soft: "var(--emerald-soft)",
          border: "var(--emerald-border)",
        },
        amber: {
          signal: "var(--amber-signal)",
          soft: "var(--amber-soft)",
          border: "var(--amber-border)",
        },
        danger: {
          signal: "var(--danger-signal)",
          soft: "var(--danger-soft)",
          border: "var(--danger-border)",
        },
      },
    },
  },
  plugins: [],
};

export default config;
