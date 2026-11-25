import clsx from 'clsx';
import type { ReactNode } from 'react';
import styles from './Terminal.module.css';

export type Line = { text: ReactNode; tone?: 'prompt' | 'muted' | 'ok' | 'accent' };

/** A terminal window whose lines appear one after another (static when motion is reduced). */
export default function Terminal({ title, lines, step = 0.45 }: { title: string; lines: Line[]; step?: number }) {
  return (
    <div className={styles.window} role="img" aria-label={`Terminal: ${title}`}>
      <div className={styles.bar}>
        <span className={styles.dot} />
        <span className={styles.dot} />
        <span className={styles.dot} />
        <span className={styles.title}>{title}</span>
      </div>
      <pre className={styles.body}>
        {lines.map((line, index) => (
          <span
            key={index}
            className={clsx(styles.line, line.tone && styles[line.tone])}
            style={{ animationDelay: `${index * step}s` }}
          >
            {line.text}
            {'\n'}
          </span>
        ))}
        <span className={styles.cursor} style={{ animationDelay: `${lines.length * step}s` }} />
      </pre>
    </div>
  );
}
