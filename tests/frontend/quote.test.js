const {quoteText}=require('../../frontend/quote');

test('a selection becomes quote lines with an empty line for the comment',()=>{
  expect(quoteText('Для heretic установщик соберёт\nмодель сам.   ')).toBe('> Для heretic установщик соберёт\n> модель сам.\n\n');
  expect(quoteText('a\r\n\r\nb')).toBe('> a\n>\n> b\n\n');
  expect(quoteText('  \n ')).toBe('');
  expect(quoteText(undefined)).toBe('');
});

test('a very long selection is cut at a word',()=>{
  const out=quoteText('слово '.repeat(2000));
  expect(out.length).toBeLessThan(4100);
  expect(out.endsWith('слово …\n\n')).toBe(true);
});

test('a quote with a comment is one message',()=>{
  const {quoteMessage}=require('../../frontend/quote');
  expect(quoteMessage('строка\n','  почему?  ')).toBe('> строка\n\nпочему?');
  expect(quoteMessage('строка','')).toBe('> строка');
});
