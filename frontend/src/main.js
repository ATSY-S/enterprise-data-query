import { createApp } from 'vue'
import axios from 'axios'
import ElementPlus, { ElMessage } from 'element-plus'
import 'element-plus/dist/index.css'
// 不设中文语言包时，分页会显示 "20/page"、"Go to"，日期控件也会是英文
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import {
  DataAnalysis, ChatDotRound, UploadFilled, Tickets, Checked, Clock, Document, InfoFilled,
  Star, StarFilled, Setting, Monitor, User, Lock, Bell, Search, Moon, Sunny, Connection,
  DataBoard, Collection, Files, Odometer, Operation, Key, TrendCharts, Share, Warning,
  Refresh, CircleCheck, Avatar, SwitchButton, Histogram, Coin, Cpu, Notebook, Download,
  ArrowDown, Plus, Delete, Edit, View, Close, Check, Promotion, Reading, Management,
  List, Histogram as HistogramIcon, PieChart, DataLine, Grid, Postcard, Message, ChatLineRound
} from '@element-plus/icons-vue'
import App from './App.vue'
import './styles/main.css'

// 会话过期（401）时清掉本地登录态并回到登录页，避免页面停在半登录状态
axios.interceptors.response.use(r => r, err => {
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

// 深色模式：跟随本地偏好，切换时同步 html[data-theme]
export function applyTheme(t) {
  document.documentElement.setAttribute('data-theme', t === 'dark' ? 'dark' : 'light')
  localStorage.setItem('dq_theme', t === 'dark' ? 'dark' : 'light')
}
applyTheme(localStorage.getItem('dq_theme') || 'light')

const app = createApp(App)
app.use(ElementPlus, { locale: zhCn })
window.$message = ElMessage
const ICONS = {
  DataAnalysis, ChatDotRound, UploadFilled, Tickets, Checked, Clock, Document, InfoFilled,
  Star, StarFilled, Setting, Monitor, User, Lock, Bell, Search, Moon, Sunny, Connection,
  DataBoard, Collection, Files, Odometer, Operation, Key, TrendCharts, Share, Warning,
  Refresh, CircleCheck, Avatar, SwitchButton, Histogram, Coin, Cpu, Notebook, Download,
  ArrowDown, Plus, Delete, Edit, View, Close, Check, Promotion, Reading, Management,
  List, PieChart, DataLine, Grid, Postcard, Message, ChatLineRound
}
for (const [name, comp] of Object.entries(ICONS)) app.component(name, comp)
app.mount('#app')
