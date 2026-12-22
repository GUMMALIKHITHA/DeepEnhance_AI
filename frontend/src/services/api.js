import axios from "axios";

const API = axios.create({
  baseURL: "https://deepenhance-ai.onrender.com",
  timeout: 0,
});

export default API;
