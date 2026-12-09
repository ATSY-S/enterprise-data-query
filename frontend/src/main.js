import { createApp } from 'vue'
import axios from 'axios'
import ElementPlus, { ElMessage } from 'element-plus'
import 'element-plus/dist/index.css'
// 不设中文语言包时，分页会显示 "20/page"、"Go to"，日期控件也会是英文
import zhCn from 'element-plus/es/locale/lang/zh-cn'
// 只注册实际用到的图标：整包 @element-plus/icons-vue 会多出几百个未使用的图标
import { DataAnalysis, ChatDotRound, UploadFilled, Tickets, Checked, Clock, Document, InfoFilled } from '@element-plus/icons-vue'
import App from './App.vue'
import './styles/main.css'

// 会话过期（401）时清掉本地登录态并回到登录页，避免页面停在半登录状态
axios.interceptors.response.use(r => r, err => {
  // 后端统一返回 {code, message, data}，把 message 提出来，
  // 否则页面会显示 "Request failed with status code 429" 这种英文原文
  const msg = err.response?.data?.message
  if (msg) err.message = msg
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
app.use(ElementPlus, { locale: zhCn })
// 早期几个页面用 window.$message 调提示（导出失败、没选目标表、下载失败），
// 但这个全局一直没挂上，于是提示全是空转：用户点了没反应，还以为点坏了。
// 统一挂一次，后面新增的页面也不会再踩。
window.$message = ElMessage
// 侧边栏菜单按字符串名用 <component :is="...">，必须全局注册才能按名解析
const ICONS = { DataAnalysis, ChatDotRound, UploadFilled, Tickets, Checked, Clock, Document, InfoFilled }
for (const [name, comp] of Object.entries(ICONS)) app.component(name, comp)
app.mount('#app')
