import axios from "axios";

const API = axios.create({
  baseURL: "https://deepenhance-ai.onrender.com",
});

export default API;
