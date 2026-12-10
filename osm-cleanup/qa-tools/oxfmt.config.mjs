import { defineConfig } from 'oxfmt'

export default defineConfig({
  useTabs: false,
  tabWidth: 2,
  printWidth: 100,
  singleQuote: true,
  quoteProps: 'as-needed',
  trailingComma: 'all',
  semi: false,
  arrowParens: 'always',
  endOfLine: 'lf',
  sortImports: { newlinesBetween: false },
  sortPackageJson: true,
  // keep in sync with oxlint.config.mjs
  ignorePatterns: ['**/data/**', '**/fixtures/**'],
})
