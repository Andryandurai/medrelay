import js from '@eslint/js'
import prettier from 'eslint-config-prettier'
import jsxA11y from 'eslint-plugin-jsx-a11y'
import reactHooks from 'eslint-plugin-react-hooks'
import globals from 'globals'
import tseslint from 'typescript-eslint'

// ESLint 9 line: eslint-plugin-jsx-a11y 6.10 supports ESLint <= 9.
export default tseslint.config(
  { ignores: ['dist', 'coverage'] },
  {
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, ...tseslint.configs.recommended, jsxA11y.flatConfigs.recommended],
    languageOptions: { ecmaVersion: 2022, globals: { ...globals.browser, ...globals.node } },
    plugins: { 'react-hooks': reactHooks },
    // Only the two classic hook rules: the plugin's v7 preset adds React Compiler rules.
    rules: { 'react-hooks/rules-of-hooks': 'error', 'react-hooks/exhaustive-deps': 'warn' },
  },
  {
    // Test fixtures are not product UI.
    files: ['**/*.test.{ts,tsx}'],
    rules: Object.fromEntries(Object.keys(jsxA11y.rules).map((r) => [`jsx-a11y/${r}`, 'off'])),
  },
  prettier,
)
