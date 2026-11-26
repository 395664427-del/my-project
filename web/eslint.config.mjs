import js from "@eslint/js";
import globals from "globals";

export default [
  { ignores: ["tools/**", "demo/**", "**/*.min.js"] },
  js.configs.recommended,
  {
    files: ["app/**/*.js", "*.js"],
    languageOptions: {
      ecmaVersion: 2022,
      sourceType: "module",
      globals: { ...globals.browser },
    },
    rules: {
      "no-unused-vars": ["warn", { argsIgnorePattern: "^_", varsIgnorePattern: "^_" }],
      "no-console": "off",
      "no-empty": ["error", { allowEmptyCatch: true }],
      eqeqeq: ["warn", "smart"],
    },
  },
];
