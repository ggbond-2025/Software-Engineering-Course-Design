import { useLayoutEffect, useRef, type ReactNode, type ComponentProps } from 'react'
import { X } from 'lucide-react'

export function IconButton({ label, className = '', ...props }: ComponentProps<'button'> & { label: string }) {
  return <button type="button" className={'icon-button ' + className} title={label} aria-label={label} {...props} />
}

export function Modal({ title, close, children, anchorId }: { anchorId?:string; title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  const motion = useRef<Animation | null>(null)
  useLayoutEffect(() => {
    const dialog = ref.current!
    const tile = anchorId && document.querySelector<HTMLElement>(`.lightTile[data-device="${CSS.escape(anchorId)}"]`)
    dialog.showModal()
    if (!tile) return () => dialog.close()
    function position() {
      if (!tile) return
      const rect = tile.getBoundingClientRect()
      const x = rect.left + rect.width / 2
      const y = rect.top + rect.height / 2
      const left = Math.max(12, Math.min(innerWidth - dialog.offsetWidth - 12, x - dialog.offsetWidth / 2))
      const top = Math.max(12, Math.min(innerHeight - dialog.offsetHeight - 12, y - dialog.offsetHeight / 2))
      dialog.style.left = left + 'px'
      dialog.style.top = top + 'px'
      dialog.style.transformOrigin = (x-left)+'px '+(y-top)+'px'
    }
    position()
    const observer = new ResizeObserver(position)
    observer.observe(dialog)
    window.addEventListener('resize', position)
    if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      motion.current = dialog.animate([{transform:'scale(.58)',opacity:0},{transform:'scale(1)',opacity:1}],
        {duration:180,easing:'ease-out'})
    }
    return () => {
      observer.disconnect()
      window.removeEventListener('resize', position)
      motion.current?.cancel()
      dialog.close()
    }
  }, [anchorId])
  function dismiss() {
    const animation=motion.current
    if (!animation) return close()
    if (animation.playbackRate<0) return
    animation.onfinish=close
    animation.reverse()
  }
  return <dialog ref={ref} className={anchorId?'tileDetail':undefined} aria-label={title}
    onCancel={event=>{event.preventDefault();dismiss()}}
    onClick={event => { if (event.target === ref.current) dismiss() }}>
    <section className="p-6">
      <header className="flex items-center justify-between gap-3 mb-5">
        <h2>{title}</h2>
        <IconButton className="close" label="关闭" onClick={dismiss}><X size={18}/></IconButton>
      </header>
      {children}
    </section>
  </dialog>
}
