module.exports = {
  testEnvironment: 'jsdom',
  testMatch: ['<rootDir>/tests/frontend/**/*.test.js'],
  clearMocks: true,
  // Many tests load the whole panel into jsdom. Beside the backend tests on a busy computer that alone takes more
  // than Jest's 5 seconds; the limit is here to stop a test that hangs, not to measure speed.
  testTimeout: 60000,
};
