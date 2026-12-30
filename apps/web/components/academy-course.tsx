import { Button, Card } from "@mos/ui";
import { Check, Play } from "lucide-react";
import Link from "next/link";
import type { CSSProperties } from "react";

import { Art } from "@/components/art";
import { ChannelLogo } from "@/components/channel-logo";
import {
  type Chapter,
  type Course,
  type Lesson,
  type LessonRef,
  about,
  canOpen,
  chapterState,
  continueLabel,
  lessonHref,
  lessonState,
  minutes,
  moduleArt,
  moduleBrand,
  secondsLeft,
  share,
} from "@/lib/academy";

/**
 * A chapter's picture: the channel's official logo for a channel chapter (owner, 2026-12-21:
 * "why are we not using the official WhatsApp logo everywhere where it's relevant"), else one
 * of the app's 3D icons.
 */
export function ChapterMark({ icon, size }: { icon: string; size: number }) {
  const brand = moduleBrand(icon);
  return brand ? <ChannelLogo channel={brand} size={size} /> : <Art name={moduleArt(icon)} size={size} />;
}

/** How far along a course is: "12 of 49 finished", the bar, and the watching left when known. */
export function CourseProgress({ course, lang }: { course: Course; lang: string }) {
  const left = secondsLeft(course, lang);
  const done = course.total > 0 && course.finished >= course.total;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-sm">
        <span className="font-medium">
          {course.finished} of {course.total} finished
        </span>
        {!done && left ? <span className="text-fg-muted">{about(left)} to go</span> : null}
      </div>
      <div
        className="mos-meter"
        style={{ "--at": share(course.finished, course.total) } as CSSProperties}
        role="progressbar"
        aria-label={`Your progress in ${course.title}`}
        aria-valuemin={0}
        aria-valuemax={course.total}
        aria-valuenow={course.finished}
      />
    </div>
  );
}

/** The chapter and lesson of a course's next lesson, with the lesson itself for its cover. */
function nextOf(course: Course): { chapter: Chapter; lesson: Lesson } | null {
  const next = course.next_lesson;
  if (!next) return null;
  for (const chapter of course.chapters) {
    const lesson = chapter.lessons.find((l) => l.id === next.id);
    if (lesson) return { chapter, lesson };
  }
  return null;
}

/**
 * The course that leads the Academy: what it is, how far the learner has come, and one button
 * that opens the next unfinished lesson (owner, 2026-12-22: "the user should look forward to
 * finish all of them in 1 go").
 */
export function CourseLead({ base, course, lang }: { base: string; course: Course; lang: string }) {
  const next = course.next_lesson;
  const label = continueLabel(course);
  const found = nextOf(course);
  const done = course.total > 0 && course.finished >= course.total;
  const first = course.chapters[0]?.lessons[0];
  return (
    <Card className="flex flex-col gap-6 p-6 sm:p-8 lg:flex-row lg:items-center lg:gap-10">
      <div className="flex min-w-0 flex-1 flex-col gap-5">
        <div className="flex flex-col gap-2">
          <p className="text-sm font-medium text-fg-muted">
            Course · {course.chapters.length} chapters · {course.total} lessons
          </p>
          <h2
            id={`course-${course.id}`}
            className="mos-premium scroll-mt-24 text-[2rem] leading-tight text-balance sm:text-[2.5rem]"
          >
            {course.title}
          </h2>
          <p className="max-w-2xl text-[0.9375rem] leading-relaxed text-pretty text-fg-muted">{course.summary}</p>
        </div>
        <CourseProgress course={course} lang={lang} />
        {next && label ? (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <Button asChild size="lg">
              <Link href={lessonHref(base, next.id)}>
                <Play aria-hidden="true" />
                {label}
              </Link>
            </Button>
            <p className="min-w-0 text-sm text-fg-muted">
              Lesson {next.position}, chapter {next.chapter}: <span className="font-medium text-fg">{next.title}</span>
            </p>
          </div>
        ) : done ? (
          <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
            <p className="text-[0.9375rem] font-medium">You have finished the whole course.</p>
            {first && canOpen(first) && (
              <Button asChild variant="secondary">
                <Link href={lessonHref(base, first.id)}>Watch it again from lesson 1</Link>
              </Button>
            )}
          </div>
        ) : null}
      </div>
      {found && (
        <Link
          href={lessonHref(base, found.lesson.id)}
          className="mos-cover w-full shrink-0 lg:w-80"
          aria-label={`Open lesson ${found.lesson.position}: ${found.lesson.title}`}
        >
          <LessonPicture lesson={found.lesson} icon={found.chapter.icon} size={88} eager />
          <span className="mos-cover-done">{course.finished > 0 ? "Up next" : "Start here"}</span>
          <CoverTime lesson={found.lesson} lang={lang} />
        </Link>
      )}
    </Card>
  );
}

/** A course that follows the lead one: its name, what it is, and how far along the learner is. */
export function CourseHeading({ base, course, lang }: { base: string; course: Course; lang: string }) {
  const next = course.next_lesson;
  const label = continueLabel(course);
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-fg-muted">
            Course · {course.chapters.length} chapters · {course.total} lessons
          </p>
          <h2 id={`course-${course.id}`} className="mt-1 scroll-mt-24 text-2xl font-semibold tracking-tight">
            {course.title}
          </h2>
          <p className="mt-1 max-w-2xl text-[0.9375rem] text-fg-muted">{course.summary}</p>
        </div>
        {next && label && (
          <Button asChild variant="secondary">
            <Link href={lessonHref(base, next.id)}>
              {label}: lesson {next.position}
            </Link>
          </Button>
        )}
      </div>
      <div className="max-w-xl">
        <CourseProgress course={course} lang={lang} />
      </div>
    </div>
  );
}

/**
 * A course as a path: its chapters in order, joined by a rail, each with its lessons. What is
 * finished carries a tick, and the lesson to open next is ringed and says "Up next".
 */
export function CoursePath({ base, course, lang }: { base: string; course: Course; lang: string }) {
  const next = course.next_lesson;
  return (
    <ol className="mos-path" aria-label={`${course.title}: chapters`}>
      {course.chapters.map((chapter) => {
        const state = chapterState(chapter, next);
        const finished = chapter.lessons.filter((l) => l.finished_at).length;
        return (
          <li key={chapter.id} className="mos-path-step" data-state={state === "ahead" ? undefined : state}>
            <span className="mos-node" data-state={state === "ahead" ? undefined : state} aria-hidden="true">
              {state === "done" ? <Check className="size-4" strokeWidth={3} /> : chapter.number}
            </span>
            <div className="min-w-0">
              <p className="text-[0.8125rem] font-medium text-fg-muted">
                Chapter {chapter.number}
                {finished > 0 && ` · ${finished} of ${chapter.lessons.length} finished`}
              </p>
              <h3
                id={`chapter-${chapter.id}`}
                className="scroll-mt-24 text-[1.0625rem] leading-snug font-semibold text-balance"
              >
                {chapter.title}
              </h3>
              <p className="mt-0.5 text-sm text-pretty text-fg-muted">{chapter.summary}</p>
            </div>
            <ul className="mos-path-wide grid gap-3 xl:grid-cols-2" aria-labelledby={`chapter-${chapter.id}`}>
              {chapter.lessons.map((lesson) => (
                <li key={lesson.id}>
                  <LessonRow base={base} lesson={lesson} icon={chapter.icon} lang={lang} next={next} />
                </li>
              ))}
            </ul>
          </li>
        );
      })}
    </ol>
  );
}

/** A lesson's poster, or its chapter's picture until the video has been made. */
function LessonPicture({
  lesson,
  icon,
  size,
  eager = false,
}: {
  lesson: Lesson;
  icon: string;
  size: number;
  eager?: boolean;
}) {
  return lesson.video?.poster_url ? (
    // A short-lived link to the video's own poster: no image optimizer in between.
    // eslint-disable-next-line @next/next/no-img-element
    <img src={lesson.video.poster_url} alt="" loading={eager ? "eager" : "lazy"} />
  ) : (
    <span className="mos-cover-art">
      <ChapterMark icon={icon} size={size} />
    </span>
  );
}

function CoverTime({ lesson, lang }: { lesson: Lesson; lang: string }) {
  const length = minutes(lesson.video?.seconds[lang] ?? lesson.video?.seconds.en);
  return length ? <span className="mos-cover-time">{length}</span> : null;
}

/**
 * One lesson on the path. A lesson that can be opened (its video, or its class while the video
 * is being made) is a link; one with neither says so and is not.
 */
export function LessonRow({
  base,
  lesson,
  icon,
  lang,
  next,
}: {
  base: string;
  lesson: Lesson;
  icon: string;
  lang: string;
  next: LessonRef | null | undefined;
}) {
  const state = lessonState(lesson, next);
  const length = minutes(lesson.video?.seconds[lang] ?? lesson.video?.seconds.en);
  const inner = (
    <>
      <span className="mos-cover mos-lesson-cover">
        <LessonPicture lesson={lesson} icon={icon} size={40} />
      </span>
      <span className="mos-lesson-words">
        <span className="mos-lesson-kicker">
          <span>Lesson {lesson.position}</span>
          {length && <span>{length}</span>}
          {state === "done" && (
            <span className="mos-lesson-done">
              <Check aria-hidden="true" className="size-3" strokeWidth={3} />
              Finished
            </span>
          )}
          {state === "next" && <span className="mos-lesson-next">Up next</span>}
          {!lesson.video && <span className="tile-status">Video coming soon</span>}
        </span>
        <span className="mos-lesson-title">{lesson.title}</span>
        <span className="mos-lesson-summary">{lesson.summary}</span>
      </span>
    </>
  );
  return canOpen(lesson) ? (
    <Link
      href={lessonHref(base, lesson.id)}
      className="tile tile-link mos-lesson"
      data-state={state}
      aria-current={state === "next" ? "step" : undefined}
    >
      {inner}
    </Link>
  ) : (
    <div className="tile tile-quiet mos-lesson" data-state={state}>
      {inner}
    </div>
  );
}
