import type { Metadata } from 'next';
import './globals.css';
export const metadata: Metadata = { title: 'Open Search Pool · Console', description: 'Search infrastructure control center' };
export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) { return <html lang='zh-CN'><body>{children}</body></html>; }
