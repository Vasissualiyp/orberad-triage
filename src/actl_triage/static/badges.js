// The badges of agents' cards: flags of the owner's rules, and a shared checkout or branch.
// Everything comes from `card.x.triage`; core draws the strings as text.

const LABEL_MAX = 300;

const list = (value) => (Array.isArray(value) ? value : []);

const cut = (text) => (text.length > LABEL_MAX ? `${text.slice(0, LABEL_MAX - 1)}…` : text);

export function flagsBadge(card) {
  const flags = list(card.x?.triage?.flags);
  if (!flags.length) return null;
  const label = cut(flags.map((flag) => String(flag?.text ?? '')).join('; '));
  const text = flags.length > 1 ? String(flags.length) : '';
  return { glyph: '⚑', text, tone: 'warn', label };
}

export function conflictsBadge(card) {
  const sids = list(card.x?.triage?.conflicts);
  if (!sids.length) return null;
  const label = cut(`Shares a checkout or branch with ${sids.join(', ')}`);
  return { glyph: '⚔', text: '', tone: 'warn', label };
}

export function register(sdk) {
  const add = (id, order, render) =>
    sdk.points.contribute('core.badges', { id, place: 'card', order, render });
  add('triage.flags', 60, flagsBadge);
  add('triage.conflicts', 61, conflictsBadge);
}
