// 后端接口调用
import axios from 'axios'

export const postPortfolio = ({ items, startDate, endDate }) => axios.post('/api/portfolio', {
  items,
  start_date: startDate,
  end_date: endDate
})

export const postFundNameBatch = (codes) => axios.post('/api/fund-name/batch', { codes })

export const getFundSearch = (query, signal) => axios.get('/api/fund-search', {
  params: { q: query },
  signal
})
