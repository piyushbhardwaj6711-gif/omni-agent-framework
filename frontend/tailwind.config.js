/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        // PONDO warm executive light identity
        // canvas = crisp warm stone backgrounds, soft/overlay = pure white cards,
        // ivory = obsidian charcoal ink, brand = burnished amber gold, bronze = crisp hairlines.
        canvas: {
          DEFAULT: '#F4F1EA', // warm stone — primary workspace canvas
          deep: '#EAE5DB',    // recessed wells (code wells, secondary inputs)
          soft: '#FFFFFF',    // pure white — sidebar / panels / primary inputs
          raised: '#EFEAE0',  // hover states, subtle pills
          overlay: '#FFFFFF', // crisp elevated cards
        },
        bronze: {
          DEFAULT: '#D8CFC1', // clear hairline — borders
          light: '#BFB3A1',   // hover & input borders
          faint: '#EAE4D8',   // subtle internal dividers
        },
        ivory: {
          DEFAULT: '#181512', // primary ink text (~17.4:1 on white)
          muted: '#474038',   // secondary text (~9.4:1 on white)
          faint: '#574F45',   // tertiary metadata (~7.2:1 on white — AA/AAA safe)
        },
        ink: {
          DEFAULT: '#181512', // crisp dark text on gold surfaces
          muted: '#3E362E',
        },
        brand: {
          // Burnished amber gold — primary accent with AA/AAA text steps
          50: '#FEF9EE',
          100: '#FBEFD5',
          200: '#F5DFB0',
          300: '#8C5808',
          400: '#8C5808',     // accessible on white/light surfaces (>= 5.8:1)
          500: '#D99B2B',     // rich gold CTA fill (paired with ink #181512 >= 7.5:1)
          hover: '#E5AD44',   // bright gold CTA hover fill (paired with ink #181512 >= 9.2:1)
          600: '#9E660B',
          700: '#754705',     // >= 7.4:1 on white, >= 6.4:1 on brand-100
          800: '#5B3502',     // >= 9.8:1 on white & brand-100
          900: '#3D2200',
          950: '#241400',
        },
        peach: {
          // Soft peach — secondary accent
          50: '#FEF9F2',
          100: '#FCF0E1',
          200: '#F8E3CA',
          300: '#F2D3AC',
          400: '#9C5E2A',
          500: '#DFA66F',
          600: '#9C5E2A',
          700: '#7E491E',
          800: '#5E3412',
          900: '#42230A',
        },
        success: {
          // Crisp forest emerald
          100: '#E8F5EC',
          200: '#C6E6CF',
          400: '#1D6B3A',     // >= 6.4:1 on success-100 & white
          500: '#227A43',
          600: '#1A5E34',
          700: '#14532D',
        },
        warning: {
          // Deep amber-ochre
          100: '#FEF3D6',
          200: '#F9DE9D',
          300: '#784400',
          400: '#854F00',     // >= 5.9:1 on warning-100 & white
          500: '#9A5D00',
          600: '#7D4A00',
          700: '#6E3F00',
        },
        danger: {
          // Clear crimson-rose
          100: '#FDE8E6',
          200: '#F8C8C4',
          400: '#A32219',     // >= 6.3:1 on danger-100 & white
          500: '#B92B20',
          600: '#9E2118',
          700: '#7F1912',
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
