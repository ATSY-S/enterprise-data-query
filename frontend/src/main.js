import { createApp } from 'vue'
import axios from 'axios'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import * as Icons from '@element-plus/icons-vue'
import App from './App.vue'
import './styles/main.css'

// 会话过期（401）时清掉本地登录态并回到登录页，避免页面停在半登录状态
axios.interceptors.response.use(r => r, err => {
  if (err.response?.status === 401) {
    localStorage.removeItem('dq_token')
    localStorage.removeItem('dq_user')
    if (!window.__loginExpired) {
      window.__loginExpired = true
      alert('登录已过期，请重新登录')
      window.location.reload()
    }
  }
  return Promise.reject(err)
})

const app = createApp(App)
app.use(ElementPlus)
for (const [key, comp] of Object.entries(Icons)) app.component(key, comp)
app.mount('#app')
