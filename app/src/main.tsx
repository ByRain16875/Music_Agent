import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App'
import './styles.css'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

// Remote fonts should never delay the first render of the library.
const fonts = document.querySelector<HTMLLinkElement>('link[rel=preload][as=style]')
if (fonts) fonts.rel = 'stylesheet'
