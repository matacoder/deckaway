const { localModelFiles } = require('../../frontend/local-models.js');

const recipe = { model: { size: 30, files: [{ name: 'm-1.gguf', size: 10 }, { name: 'm-2.gguf', size: 20 }],
  patch: { file: { name: 'patch.gguf', size: 5 } } } };

test('files of a multi-file model are found by name and size, the rest is downloaded', () => {
  const found = [{ name: 'M-1.gguf', size: 10, path: 'C:\\m\\M-1.gguf' }, { name: 'm-2.gguf', size: 19 }, { name: 'patch.gguf', size: 5 }];
  expect(localModelFiles(recipe, found)).toEqual({ total: 3, found: 2, download: 20 });
  expect(localModelFiles(recipe, [])).toEqual({ total: 3, found: 0, download: 35 });
});
