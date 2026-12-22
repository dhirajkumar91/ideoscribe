const configuredUrl = import.meta.env.VITE_API_BASE_URL

if (!configuredUrl) {
  throw new Error("VITE_API_BASE_URL is not configured.")
}

// "/" means the API has the same address as the website (live site).
const API_BASE_URL = configuredUrl.replace(/\/+$/, "")

export default API_BASE_URL
