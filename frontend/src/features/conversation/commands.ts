/** Slash commands in the typed box (ADR 029). Never sent to the partner or analysed. */
export type CommandName =
  "scene" | "do" | "poke" | "suggest" | "say" | "english" | "replay" | "end" | "help";

export const COMMANDS: { name: CommandName; usage: string; description: string }[] = [
  { name: "suggest", usage: "/suggest", description: "Three things you could say now" },
  { name: "say", usage: "/say <English>", description: "How to say something in Japanese" },
  { name: "english", usage: "/english", description: "Translate your partner's last reply" },
  { name: "scene", usage: "/scene <what happens>", description: "Change the scene" },
  {
    name: "do",
    usage: "/do <what you do>",
    description: "Do something and see how it turns out (luck is drawn fairly)",
  },
  {
    name: "poke",
    usage: "/poke [name]",
    description: "Nudge your partner (or the one you name) to do something",
  },
  { name: "replay", usage: "/replay", description: "Play the last reply again" },
  { name: "end", usage: "/end", description: "End the session" },
  { name: "help", usage: "/help", description: "List the commands" },
];

export const NEEDS_TEXT: ReadonlySet<CommandName> = new Set(["say", "scene", "do"]);

/** The command typed, if the text is one; ``known`` false for an unknown name. */
export function parseCommand(text: string): { name: string; arg: string; known: boolean } | null {
  const match = /^\s*[/／](\S*)\s*([\s\S]*)$/.exec(text);
  if (!match) return null;
  const name = (match[1] ?? "").toLowerCase();
  return { name, arg: (match[2] ?? "").trim(), known: COMMANDS.some((c) => c.name === name) };
}

/** Which partner a /poke names (ADR 048): the second one by their name, the first by theirs;
 * undefined for no name; null if nobody here is called that. */
export function pokeTarget(
  arg: string,
  partner: string | null | undefined,
  companion: string | null | undefined,
): "partner" | "second" | undefined | null {
  const name = arg.trim().replace(/(さん|くん|君|ちゃん)$/, "");
  if (!name) return undefined;
  if (companion && name === companion) return "second";
  if (partner && name === partner) return "partner";
  return null;
}

/** Commands matching what has been typed after the slash, while no argument is typed yet. */
export function matchingCommands(text: string) {
  const match = /^\s*[/／](\S*)$/.exec(text);
  if (!match) return [];
  const typed = (match[1] ?? "").toLowerCase();
  return COMMANDS.filter((c) => c.name.startsWith(typed));
}
