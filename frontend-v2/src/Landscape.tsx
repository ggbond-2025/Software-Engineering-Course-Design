import type { Scene } from './home'

const palette = {
  morning: ['#ffbc79','#ffe8a4','#ffc26e','#fa994f','#eb733a'],
  away: ['#85c9ff','#def5ff','#92cef4','#599deb','#357ad7'],
  home: ['#8cdecd','#ebffce','#8bdbac','#44bf9a','#209585'],
  night: ['#756bef','#e2d8fb','#aaa3f9','#8478e8','#5853bb'],
}

function Pine({ x, y, size = 1 }: { x: number; y: number; size?: number }) {
  return <path transform={`translate(${x} ${y}) scale(${size})`} d="M0 0l-5 12h2l-5 10h3l-6 10H11L5 22h3L3 12h2Z"/>
}

// Each scene uses its own SVG ids so gradients remain local when navigating.
export function Landscape({ scene }: { scene: Scene }) {
  const [sky, horizon, back, mid, front] = palette[scene]
  return <svg aria-hidden="true" viewBox="0 0 160 88" className="landscape">
    <defs>
      <linearGradient id={scene} x2="0" y2="1">
        <stop stopColor={sky}/><stop offset=".68" stopColor={horizon}/>
      </linearGradient>
    </defs>
    <path fill={`url(#${scene})`} d="M0 0h160v88H0z"/>
    {scene === 'night' ? <>
      <path fill="#fffbe3" d="M113 13a16 16 0 1 0 17 22 18 18 0 0 1-17-22"/>
      <g fill="white">
        <path d="m84 17 1 4 4 1-4 1-1 4-1-4-4-1 4-1Zm57 6 1 3 3 1-3 1-1 3-1-3-3-1 3-1Z"/>
        {[64,78,92,102,127,135,151].map((x,i)=><circle key={x} cx={x} cy={[14,38,31,8,17,43,11][i]} r="1"/>)}
      </g>
    </> : <>
      <circle cx={scene === 'morning' ? 106 : 91} cy={scene === 'morning' ? 43 : 26}
        r={scene === 'morning' ? 21 : 10} fill="#fffbd6"/>
      <path fill="white" opacity=".79" d="M120 27q1-5 7-5a8 8 0 0 1 15 1q6 0 8 4ZM47 38q1-4 6-4a6 6 0 0 1 11 0q6 0 7 4Z"/>
    </>}
    <path fill={back} d="M0 50 38 33 54 45 69 40 104 56 146 33 168 49V90H0Z"/>
    {scene === 'away' && <g fill={mid}>
      <path d="M89 75V47h12v28m4 0V35h11v40m5 0V43h8v32m5 0V30h9v45m4 0V39h14v36"/>
      <path fill="white" d="m85 22 16-4-9-9 4-1 15 7 16-4q7 0 2 4l-17 6-8 12-4 1 4-12-14 3-7-5 2-1Z"/>
    </g>}
    <path fill={mid} d="M0 56Q41 38 89 56T170 43V92H0Z"/>
    {scene === 'home' && <>
      <path fill="#fff5d4" d="M97 65V44l16-14 17 14v21Z"/>
      <path fill="#c5edde" d="M130 65V44h13v21Z"/>
      <path fill="#187975" d="m92 46 21-19h16l18 19h-19l-15-13-15 13ZM105 50h8v15h-8zm13 0h6v7h-6z"/>
    </>}
    <g fill={front}>
      <path d="M0 74Q30 55 80 67T165 52V90H0Z"/>
      {scene !== 'away' && <><Pine x={152} y={32}/><Pine x={141} y={47} size={.75}/><Pine x={80} y={49} size={.65}/></>}
      {scene === 'night' && <><Pine x={125} y={45}/><Pine x={98} y={51}/></>}
    </g>
  </svg>
}
