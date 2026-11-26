/** @type {import('tailwindcss').Config} */
module.exports = {
  content: ['./src/**/*.{js,jsx,ts,tsx,md,mdx}', './docs/**/*.{md,mdx}'],
  darkMode: ['class', '[data-theme="dark"]'],
  corePlugins: { preflight: false }, // Docusaurus (Infima) owns the base styles
  theme: { extend: {} },
  plugins: [],
};
