/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{vue,js,ts,jsx,tsx}'],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Inter', '-apple-system', 'BlinkMacSystemFont', '"PingFang SC"', '"Microsoft YaHei"', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'SFMono-Regular', 'Menlo', 'monospace'],
      },
      colors: {
        brand: {
          DEFAULT: '#FF6900',
          50: '#FFF4ED',
          100: '#FFE6D5',
          500: '#FF6900',
          600: '#E55C00',
        },
        canvas: {
          light: '#F8FAFC',
          dark: '#0B0E14',
        },
        surface: {
          light: '#FFFFFF',
          dark: '#12161F',
        },
        line: {
          light: '#E2E8F0',
          dark: '#1E2636',
        },
      },
    },
  },
  plugins: [],
}
