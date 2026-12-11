/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // PONDO light identity
        // canvas = warm cream backgrounds, ivory = ink text, brand = gold accent,
        // peach = soft warm accent, bronze = hairlines and borders, ink = text on gold.
        canvas: {
          DEFAULT: '#F7F2E9', // warm cream — primary background
          deep: '#F1EADF',    // recessed areas (inputs, code wells)
          soft: '#FFFDF9',    // near-white — sidebar / panels
          raised: '#F5EEE2',  // elevated hovers, pills
          overlay: '#FFFCF7', // cards and elevated surfaces
        },
        bronze: {
          DEFAULT: '#E7DDCE', // warm hairline — borders
          light: '#D6C7B2',   // hover borders
          faint: '#F0E8DC',   // subtle dividers
        },
        ivory: {
          DEFAULT: '#28221C', // primary ink text
          muted: '#6D6358',   // secondary text
          faint: '#71665A',   // tertiary text / timestamps on cream surfaces
        },
        ink: {
          DEFAULT: '#241F19', // readable text on gold surfaces
          muted: '#4A4138',
        },
        brand: {
          // Warm gold — primary accent
          50: '#FEFAF2',
          100: '#FBF0DA',
          200: '#F6E2BC',
          300: '#9C6A12',
          400: '#B47A1D',
          500: '#D9A24A',
          600: '#B8801F',
          700: '#956616',
          800: '#744E12',
          900: '#55390E',
          950: '#2F1F07',
        },
        peach: {
          // Soft peach — secondary accent
          50: '#FEF9F2',
          100: '#FCF0E1',
          200: '#F8E3CA',
          300: '#F2D3AC',
          400: '#EABE8C',
          500: '#DFA66F',
          600: '#C78752',
          700: '#A66A3D',
          800: '#7E4F2D',
          900: '#5A3820',
        },
        success: {
          // Warm sage green — kept muted to stay on-palette
          100: '#EAF2E7',
          200: '#D8E6D3',
          400: '#3F7A4C',
          500: '#5E9167',
          600: '#4A7A55',
          700: '#365D40',
        },
        warning: {
          // Warm amber
          100: '#FBF1DC',
          200: '#F6E3BF',
          400: '#94651A',
          500: '#C99A55',
          600: '#A67C3F',
          700: '#7D5D2D',
        },
        danger: {
          // Warm rose — no cool reds
          100: '#FBEAE6',
          200: '#F6D6CF',
          400: '#B4452F',
          500: '#CE6B59',
          600: '#AE5242',
          700: '#823C30',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'sans-serif'],
      },
      boxShadow: {
        // Soft, warm shadows only — no glow
        card: '0 1px 2px rgba(82, 61, 34, 0.04), 0 12px 32px -20px rgba(82, 61, 34, 0.20)',
        pill: '0 1px 2px rgba(82, 61, 34, 0.06)',
      },
      keyframes: {
        'fade-up': {
          '0%': { opacity: '0', transform: 'translateY(8px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
      animation: {
        'fade-up': 'fade-up 0.4s ease-out both',
      },
    },
  },
  plugins: [],
}
