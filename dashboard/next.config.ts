import type { NextConfig } from 'next';
const nextConfig: NextConfig = { async rewrites() { return [{ source: '/backend/:path*', destination: 'http://open-search-pool:8000/:path*' }]; } };
export default nextConfig;
