const { fileMatches } = require('../../frontend/files');
const { isPage, pageLinkPath } = require('../../frontend/pages');

test('HTML files are found by name, in any folder, behind file:// and on a Windows drive; web addresses are not', () => {
  const found = text => fileMatches(text).map(m => [m.file, text.slice(m.index, m.index + m.file.length)]);
  for (const [text, file] of [
    ['Готово: report.html', 'report.html'], ['открой /mnt/диск/Отчёт/index.html.', '/mnt/диск/Отчёт/index.html'],
    ['file:///tmp/out/a.html', '/tmp/out/a.html'], ['(C:\\out\\b.htm)', 'C:\\out\\b.htm'], ['`../x/c.html`', '../x/c.html'],
  ]) expect(found(text)).toEqual([[file, file]]);
  expect(found('https://example.com/a.html')).not.toContainEqual(['//example.com/a.html', '//example.com/a.html']);
  expect(found('a.html.bak')).toEqual([]);
  expect([isPage('A.HTML'), isPage('a.htm'), isPage('a.xhtml5')]).toEqual([true, true, false]);
  expect(pageLinkPath('', 'demo', 'a b.html')).toBe('/api/page_link?deck=&name=demo&path=a+b.html');
});
