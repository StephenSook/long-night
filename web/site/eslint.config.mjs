import js from '@eslint/js'
import { defineConfig, globalIgnores } from 'eslint/config'
import tseslint from 'typescript-eslint'

export default defineConfig(
  globalIgnores(['dist/**', 'test-results/**', 'e2e-shots/**']),
  {
    files: ['**/*.{mjs,ts}'],
    extends: [js.configs.recommended, tseslint.configs.recommended],
  },
)
