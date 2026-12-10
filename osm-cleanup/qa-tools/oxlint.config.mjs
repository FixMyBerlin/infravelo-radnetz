import { defineConfig } from 'oxlint'

export default defineConfig({
  plugins: ['eslint', 'typescript', 'unicorn', 'oxc'],
  options: { typeAware: true },
  // keep in sync with oxfmt.config.mjs
  ignorePatterns: ['**/data/**', '**/fixtures/**'],
  rules: {
    'typescript/switch-exhaustiveness-check': 'error',
    'eslint/no-unused-vars': [
      'warn',
      {
        argsIgnorePattern: '^_',
        varsIgnorePattern: '^_',
        destructuredArrayIgnorePattern: '^_',
        caughtErrorsIgnorePattern: '^_',
      },
    ],
  },
})
