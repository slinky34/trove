import parser from "@typescript-eslint/parser";
import hooks from "eslint-plugin-react-hooks";

// One rule only: a hook after an early return builds fine, then crashes the page when it's opened.
export default [
  {
    files: ["src/**/*.{ts,tsx}"],
    linterOptions: { reportUnusedDisableDirectives: "off" },
    languageOptions: { parser },
    plugins: { "react-hooks": hooks },
    rules: { "react-hooks/rules-of-hooks": "error" },
  },
];
