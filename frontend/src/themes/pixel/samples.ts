export interface SampleCard {
  id: string;
  icon: 'library' | 'canteen' | 'talk' | 'camera';
  title: string;
  meta: string;
  detail: string;
  tag?: string;
}

export const places: SampleCard[] = [
  { id: 'library', icon: 'library', title: '图书馆', meta: '120 m · 步行约 2 分钟', detail: '沿着林荫小路向北，红瓦建筑旁就是阅读广场。' },
  { id: 'canteen', icon: 'canteen', title: '学生食堂', meta: '280 m · 步行约 4 分钟', detail: '穿过湖边的石板路，在路口向东转，就到了午餐歇脚点。' },
];

export const events: SampleCard[] = [
  { id: 'talk', icon: 'talk', tag: '讲座', title: '人工智能前沿分享', meta: '14:00 · 图书馆', detail: '一场面向校园新朋友的午后分享。此活动为界面演示，不提供报名。' },
  { id: 'walk', icon: 'camera', tag: '活动', title: '湖畔摄影漫步', meta: '16:30 · 湖心岸边', detail: '沿湖寻找树影、水光和校园里的小细节。此路线仅作展示，不用于导航。' },
];
