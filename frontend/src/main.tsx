import React from 'react'
import ReactDOM from 'react-dom/client'
import { MotionGlobalConfig } from 'framer-motion'
import App from './App'
import { AuthProvider } from './features/auth/AuthProvider'
import AuthGate from './features/auth/AuthGate'
import './index.css'
import './styles/motion.css'

// Include fades and delayed entrances when the user opts out of motion.
const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')
function syncMotionPreference() {
  MotionGlobalConfig.skipAnimations = reducedMotion.matches
}
syncMotionPreference()
reducedMotion.addEventListener('change', syncMotionPreference)
if (import.meta.hot) {
  import.meta.hot.dispose(() => reducedMotion.removeEventListener('change', syncMotionPreference))
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <AuthProvider>
      <AuthGate>
        <App />
      </AuthGate>
    </AuthProvider>
  </React.StrictMode>,
)
