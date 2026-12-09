@extends('layout')

@section('menubar')
	@include('sub.menubar')
@endsection

{{-- ============================================================
     /finances (owner, 2026-10-27; docs/FINANCES-SECTION-PLAN.md). The overview
     COMPUTES NOTHING: each band is the partial its page leads with (the budget, revenue
     and payroll books), fed by FinancesController's same helpers. The last full year,
     fixed (owner: no picker here). The three are never added together.
     ============================================================ --}}
@section('content')
@include('finances.partials.styles')
<div class="inner_container">
    <div class="container" style="padding-bottom: var(--db-space-6);">
        <x-db.page-head title="Finances"
            description="What the City budgets, what it collects and what it pays its workforce: the budget at each stage OMB publishes it, Checkbook NYC for how the year went, and the payroll." />

        <section class="fin-band" aria-labelledby="fin-budget-h">
            <div class="fin-band-head">
                <div>
                    <h2 id="fin-budget-h" class="fin-band-title">Expense budget</h2>
                    <p class="fin-band-lead">What the City planned to spend at each stage the budget was published, and how the year went.</p>
                </div>
                <a href="{{ route('finances.budget') }}" class="db-btn db-btn-primary">Expense budget <i class="bi bi-arrow-right"></i></a>
            </div>
            @include('finances.partials.budget-book', ['bookChart' => 'ovBudget'])
        </section>

        <section class="fin-band" aria-labelledby="fin-revenue-h">
            <div class="fin-band-head">
                <div>
                    <h2 id="fin-revenue-h" class="fin-band-title">Revenue</h2>
                    <p class="fin-band-lead">What the City expected to collect, and what it collected: taxes, state and federal aid, fees.</p>
                </div>
                <a href="{{ route('finances.revenue') }}" class="db-btn db-btn-primary">Revenue <i class="bi bi-arrow-right"></i></a>
            </div>
            @include('finances.partials.revenue-book', ['bookChart' => 'ovRevenue'])
        </section>

        <section class="fin-band" aria-labelledby="fin-payroll-h">
            <div class="fin-band-head">
                <div>
                    <h2 id="fin-payroll-h" class="fin-band-title">Payroll</h2>
                    <p class="fin-band-lead">What the City paid the people it employs. No names: totals by agency and title.</p>
                </div>
                <a href="{{ route('finances.payroll') }}" class="db-btn db-btn-primary">Payroll <i class="bi bi-arrow-right"></i></a>
            </div>
            @include('finances.partials.payroll-book', ['bookChart' => 'ovPayroll'])
        </section>

        <section class="fin-band" aria-labelledby="fin-else-h">
            <h2 id="fin-else-h" class="fin-band-title">Not on these pages</h2>
            <p class="fin-band-lead" style="margin-bottom: var(--db-space-3);">City money that other sections own, so each figure has one home.</p>
            <div class="fin-elsewhere">
                <a class="db-card" href="{{ route('budgetLines') }}"><div class="db-card-body">
                    <div class="fw-semibold"><i class="bi bi-cone-striped"></i> Capital budget</div>
                    <div class="fin-note">Capital Projects › Budget lines: the capital plan, line by line.</div></div></a>
                <a class="db-card" href="{{ route('procurement.transactions') }}"><div class="db-card-body">
                    <div class="fw-semibold"><i class="bi bi-receipt"></i> Payments to vendors</div>
                    <div class="fin-note">Procurement › Transactions: every Checkbook NYC payment.</div></div></a>
                <a class="db-card" href="{{ route('procurement.nycha') }}"><div class="db-card-body">
                    <div class="fw-semibold"><i class="bi bi-building"></i> NYCHA's budget</div>
                    <div class="fin-note">NYCHA is not in the City's expense budget: its own budget and revenue.</div></div></a>
                <a class="db-card" href="{{ route('orgsAgencies') }}"><div class="db-card-body">
                    <div class="fw-semibold"><i class="bi bi-diagram-3"></i> One agency</div>
                    <div class="fin-note">Each agency's profile: its Finances tab, workforce and contracts.</div></div></a>
            </div>
        </section>

        <p class="fin-note">The three are never added together: a budget, a collection and a payroll measure different things. Payroll is paid out of the expense budget.</p>
    </div>
</div>
@endsection

@section('scripts')
	@include('finances.partials.charts-js')
@endsection
