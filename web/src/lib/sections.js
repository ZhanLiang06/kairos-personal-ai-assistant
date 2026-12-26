/** The app's pages, shared by the header tabs and the sidebar. */
const SECTIONS = [
  { href: "/", label: "chat", glyph: "▚", hint: "ask, plan, recall" },
  { href: "/finance", label: "finance", glyph: "▤", hint: "spend, budgets, goals" },
  { href: "/usage", label: "usage", glyph: "◔", hint: "tokens, cost, live calls", ownerOnly: true },
];

/** The server refuses non-owners too; this only keeps a dead link out of sight. */
export const sectionsFor = (me) => SECTIONS.filter((section) => !section.ownerOnly || me?.role === "owner");
