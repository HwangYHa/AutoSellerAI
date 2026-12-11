import { PageShell } from "@/components/page-shell";

export function PlaceholderPage({
  eyebrow,
  title,
  description,
  cards,
}: {
  eyebrow: string;
  title: string;
  description: string;
  cards: Array<[string, string]>;
}) {
  return (
    <PageShell eyebrow={eyebrow} title={title} description={description}>
      <section className="placeholderGrid">
        {cards.map(([name, detail]) => (
          <article className="placeholderCard" key={name}>
            <h3>{name}</h3>
            <p>{detail}</p>
          </article>
        ))}
      </section>
    </PageShell>
  );
}
