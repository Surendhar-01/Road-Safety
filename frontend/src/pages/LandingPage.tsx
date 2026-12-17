import { ArrowRight, BarChart3, MapPin, ShieldCheck, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Navbar } from '../components/Navbar'
import { Footer } from '../components/Footer'

export function LandingPage() {
  return (
    <>
      <Navbar />
      <main className="overflow-hidden">
        <section id="home" className="bg-gradient-to-br from-blue-50 via-white to-emerald-50 px-5 py-16 sm:px-8 sm:py-20">
          <div className="mx-auto grid max-w-7xl items-center gap-10 lg:grid-cols-2">
            <div>
              <p className="mb-4 inline-flex rounded-full bg-blue-100 px-3 py-1 text-sm font-semibold text-blue-700">AI-powered road safety intelligence</p>
              <h1 className="text-4xl font-bold leading-tight text-slate-950 sm:text-5xl lg:text-6xl">Discover Hidden Road Risks Before Accidents Happen.</h1>
              <p className="mt-6 max-w-2xl text-base leading-7 text-slate-600 sm:text-lg">RoadSage connects road complaints, images and real-world experiences to discover hidden road safety risks and support better decisions.</p>
              <div className="mt-8 flex flex-col gap-3 sm:flex-row">
                <Link to="/register" className="flex min-h-12 items-center justify-center rounded-xl bg-blue-600 px-6 font-semibold text-white shadow-lg shadow-blue-600/20">Report Road Risks</Link>
                <a href="#how-it-works" className="flex min-h-12 items-center justify-center rounded-xl border border-slate-300 bg-white px-6 font-semibold text-slate-700">See How It Works</a>
              </div>
            </div>
            <div className="relative mx-auto w-full max-w-lg rounded-3xl border border-blue-100 bg-white p-6 shadow-2xl">
              <div className="grid grid-cols-2 gap-4">
                {[['Reports', 'Connected'], ['Locations', 'Mapped'], ['Insights', 'Investigated'], ['Impact', 'Improved']].map(([title, value]) => (
                  <div key={title} className="rounded-2xl bg-slate-50 p-4">
                    <p className="text-sm text-slate-500">{title}</p><p className="mt-2 font-bold text-slate-900">{value}</p>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
        <section id="about" className="px-5 py-16 sm:px-8"><div className="mx-auto max-w-4xl text-center"><p className="font-semibold text-blue-700">About RoadSage</p><h2 className="mt-3 text-3xl font-bold text-slate-950">Turn scattered observations into actionable road safety intelligence.</h2><p className="mt-5 text-slate-600">By connecting citizen observations with official investigations, RoadSage helps uncover patterns that may be missed by isolated reports.</p></div></section>
        <section id="how-it-works" className="bg-slate-50 px-5 py-16 sm:px-8"><div className="mx-auto max-w-7xl"><h2 className="text-center text-3xl font-bold text-slate-950">How RoadSage works</h2><div className="mt-10 grid gap-5 md:grid-cols-3">{[['1', 'Share an observation', 'Citizens report road conditions and real experiences.'], ['2', 'Connect evidence', 'Reports are organized around shared road risks and locations.'], ['3', 'Support investigation', 'Authorities receive structured information for follow-up.']].map(([step, title, text]) => <article key={step} className="rounded-2xl border border-slate-200 bg-white p-6"><span className="flex size-10 items-center justify-center rounded-full bg-blue-600 font-bold text-white">{step}</span><h3 className="mt-5 font-bold text-slate-900">{title}</h3><p className="mt-2 text-sm text-slate-600">{text}</p></article>)}</div></div></section>
        <section id="features" className="px-5 py-16 sm:px-8"><div className="mx-auto max-w-7xl"><h2 className="text-center text-3xl font-bold text-slate-950">Built for safer decisions</h2><div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">{[{icon: MapPin, title:'Location context'}, {icon:ShieldCheck,title:'Secure reporting'}, {icon:Users,title:'Community insight'}, {icon:BarChart3,title:'Investigation support'}].map(({icon:Icon,title}) => <article key={title} className="rounded-2xl border border-slate-200 p-6"><Icon className="text-blue-600" /><h3 className="mt-4 font-bold text-slate-900">{title}</h3><p className="mt-2 text-sm text-slate-600">Modern tools designed for accurate, responsible road-safety collaboration.</p></article>)}</div></div></section>
        <section className="bg-blue-700 px-5 py-14 text-white sm:px-8"><div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 md:flex-row md:items-center"><div><h2 className="text-3xl font-bold">Help make every journey safer.</h2><p className="mt-2 text-blue-100">Create an account to start participating in road-risk reporting.</p></div><Link to="/register" className="flex min-h-12 items-center gap-2 rounded-xl bg-white px-6 font-semibold text-blue-700">Get started <ArrowRight size={18} /></Link></div></section>
      </main>
      <Footer />
    </>
  )
}
