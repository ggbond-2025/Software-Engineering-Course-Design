import { useEffect, useRef, type ReactNode, type ComponentProps } from 'react'
import { X } from 'lucide-react'

export function IconButton({ label, className = '', ...props }: ComponentProps<'button'> & { label: string }) {
  return <button type="button" className={'icon-button ' + className} title={label} aria-label={label} {...props} />
}

export function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const dialog = ref.current!
    dialog.showModal()
    return () => dialog.close()
  }, [])
  return <dialog ref={ref} aria-label={title} onCancel={close}
    onClick={event => { if (event.target === ref.current) close() }}>
    <section className="p-6">
      <header className="flex items-center justify-between gap-3 mb-5">
        <h2>{title}</h2>
        <IconButton className="close" label="关闭" onClick={close}><X size={18}/></IconButton>
      </header>
      {children}
    </section>
  </dialog>
}
