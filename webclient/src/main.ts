import {createApp} from 'vue'
import App from './App.vue'
import './style.css'
// The owned WebView only hosts the opener's Vue Teleport. No second login or bridge.
if(location.search!=='?builder')createApp(App).mount('#app')
