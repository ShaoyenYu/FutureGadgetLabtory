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

export const getLedgerSummary = (params) => axios.get('/api/ledger/summary', { params })

export const getLedgerTransactions = (params) => axios.get('/api/ledger/transactions', { params })

export const getLedgerFundChart = (fundId, params) => axios.get(`/api/ledger/fund/${encodeURIComponent(fundId)}/chart`, { params })

export const getLedgerPortfolioChart = (params) => axios.get('/api/ledger/portfolio/chart', { params })

export const postLedgerSync = () => axios.post('/api/ledger/sync')
