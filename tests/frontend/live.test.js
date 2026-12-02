const { applyScreenPatch } = require('../../frontend/live.js');

test('a patch drops the last lines and appends the new ones', () => {
  expect(applyScreenPatch('a\nb\nc\n', 2, ['C', 'd', ''])).toBe('a\nb\nC\nd\n');
  expect(applyScreenPatch('a\n', 5, ['x'])).toBe('x');
});

test('the page keeps at most 2000 lines', () => {
  const text = Array.from({ length: 2000 }, (_, i) => String(i)).join('\n');
  const out = applyScreenPatch(text, 0, ['new']).split('\n');
  expect(out).toHaveLength(2000);
  expect(out[0]).toBe('1');
  expect(out.at(-1)).toBe('new');
});
