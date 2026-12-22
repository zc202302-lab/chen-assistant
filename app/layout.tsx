import "./globals.css";
export const metadata={title:"晨的笔记",description:"个人笔记与文章收藏"};
export default function Layout({children}:{children:React.ReactNode}){
 return <html lang="zh-CN"><body>{children}</body></html>
}
