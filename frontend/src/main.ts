import { mount } from 'svelte'
import '@fontsource/eb-garamond/latin-500.css'
import './app.css'
import App from './App.svelte'

const app = mount(App, {
  target: document.getElementById('app')!,
})

export default app
