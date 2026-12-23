module.exports = {
  skipFiles: ["gas/", "test/"],
  mocha: { grep: "@skip-on-coverage", invert: true },
};
