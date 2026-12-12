# Display section and tab definitions

import numpy as np
import panel as pn

import matplotlib.pyplot as plt
import matplotlib.dates as mdates

import astropy.units as u
from astropy.time import Time

from exoptima.config.layout import (
    DISPLAY_MAIN_FRACTION,
    MONTH_XLABEL_STEP,
    BUTTON_WIDTH,
    BUTTON_HEIGHT,
)

from exoptima.planning.state import (
    AppState,
    ObservabilityResult,
    MultiNightObservability,
)

from exoptima.tabs.export import make_save_button
from exoptima.tabs.components import make_app_title, make_divider
from exoptima.config.computation import DEFAULT_ZENITH_AVOIDANCE_DEG

# ------------------------------------------------------------------
# Weather-loss helpers
# ------------------------------------------------------------------

def _weather_loss_for_date(app_state: AppState, date) -> tuple[float | None, str]:
    """Return expected weather loss and its label for a calendar date."""
    mode = getattr(app_state, "weather_losses_mode", "None")
    inst = getattr(app_state, "instrument", None)
    stats = getattr(getattr(inst, "observatory", None), "weather_statistics", None)

    if mode == "None" or stats is None:
        return None, ""
    if mode == "Yearly average":
        return 1.0 - stats.yearly_usable_fraction, "yearly average"
    if mode == "Monthly average":
        monthly = stats.monthly_usable_fraction
        if not monthly:
            return None, ""
        usable = monthly.get(date.strftime("%b"))
        if usable is None:
            return None, ""
        return 1.0 - usable, f"{date.strftime('%b')} average"
    return None, ""


def _weather_losses_for_nights(app_state: AppState, nights):
    """Return expected weather-loss fractions for a sequence of nights."""
    mode = getattr(app_state, "weather_losses_mode", "None")
    inst = getattr(app_state, "instrument", None)
    stats = getattr(getattr(inst, "observatory", None), "weather_statistics", None)

    if mode == "None" or stats is None:
        return None, ""
    if mode == "Yearly average":
        return np.full(len(nights), 1.0 - stats.yearly_usable_fraction), "yearly-average"
    if mode == "Monthly average" and stats.monthly_usable_fraction:
        losses = []
        for night in nights:
            usable = stats.monthly_usable_fraction.get(night.date.strftime("%b"))
            if usable is None:
                return None, ""
            losses.append(1.0 - usable)
        return np.asarray(losses, dtype=float), "monthly-average"
    return None, ""


def _add_weather_loss_box(
    ax, app_state: AppState, date, fontsize: float = 7, pad: float = 0.3
) -> None:
    mode = getattr(app_state, "weather_losses_mode", "None")
    if mode == "None":
        return
    loss, label = _weather_loss_for_date(app_state, date)
    mode_label = "monthly" if mode == "Monthly average" else "yearly"
    text = (
        f"Expected weather loss ({label}): {loss:.0%}"
        if loss is not None
        else f"Expected weather loss ({mode_label}) unavailable"
    )
    ax.text(
        0.02, 0.02, text, transform=ax.transAxes,
        ha="left", va="bottom", fontsize=fontsize,
        bbox=dict(boxstyle=f"round,pad={pad}", facecolor="white",
                  edgecolor="lightgrey", alpha=0.9),
    )


# ------------------------------------------------------------------
# Header
# ------------------------------------------------------------------

def make_header(app_state: AppState):

    # ---------------------------------
    # Scope selector
    # ---------------------------------
    scope_select = pn.widgets.RadioButtonGroup(
        name="Observability scope",
        options=["Night", "Month", "Year"],
        value="Night",
        button_type="default",
    )

    # Store selection in state
    def _on_scope_change(event):
        app_state.observability_scope = event.new

    scope_select.param.watch(_on_scope_change, "value")

    # ---------------------------------
    # Buttons
    # ---------------------------------
    compute_obs_button = pn.widgets.Button(
        name="Compute Observability",
        button_type="success",
        width=BUTTON_WIDTH,
        height=BUTTON_HEIGHT,
        disabled=True,
    )

    def _on_click_compobs(event=None):
        if app_state.on_compute_observability is not None:
            app_state.on_compute_observability()

    compute_obs_button.on_click(_on_click_compobs)

    compute_prec_button = pn.widgets.Button(
        name="Compute Precision",
        button_type="warning",
        width=BUTTON_WIDTH,
        height=BUTTON_HEIGHT,
        disabled=True,
    )

    def _on_click_compprec(event=None):
        if app_state.on_compute_precision is not None:
            app_state.on_compute_precision()

    compute_prec_button.on_click(_on_click_compprec)

    # ----------------------------------
    # Observability computing status bar
    # ----------------------------------

    status_md = pn.pane.Markdown(
        "",
        styles={
            "color": "#1565c0",
            "font-weight": "bold",
            "font-size": "11px",
            "margin-top": "6px",
        },
        width=BUTTON_WIDTH,
        height=BUTTON_HEIGHT,
    )

    def _update_status(*_):
        if app_state.is_computing_observability:
            status_md.object = "🔭 Computing observability…"
        elif app_state.is_computing_precision:
            status_md.object = "🎯 Computing precision…"
        else:
            status_md.object = ""

    app_state.param.watch(_update_status, ["is_computing_observability", "is_computing_precision"])

    # ------------------------------------------
    # Display Observability / Precision  params
    # ------------------------------------------
    def _make_observability_context_md(app_state: AppState) -> str:
        if app_state.observability is None:
            return ""  # empty until Compute Observability is run

        star = app_state.star
        inst = app_state.instrument
        c = app_state.conditions
        pp = app_state.planet_params

        ref_time_str = app_state.reference_time.iso[:16] + " UTC"

        # --------------------------------------------------
        # Transit column logic
        # --------------------------------------------------

        include_transit = (
                pp is not None and getattr(pp, "include_transit_in_observability", False)
        )

        if include_transit:
            # T0
            if pp.t0_jd is not None:
                t0_str = f"{pp.t0_jd:.5f}"
            else:
                t0_str = "--"

            # Period
            if pp.orbital_period_days is not None:
                period_str = f"{pp.orbital_period_days:.3g} d"
            else:
                period_str = "--"

            # Duration
            if pp.total_observation_duration is not None:
                dur_str = f"{pp.total_observation_duration:.2f} h"
            else:
                dur_str = "--"

            transit_cell = f"T0={t0_str}<br>P={period_str}<br>Dur={dur_str}"

            header_extra = " | Transit constraint |"
            sep_extra = " |:-----------------:|"
            row_extra = f" | {transit_cell} |"
        else:
            header_extra = ""
            sep_extra = ""
            row_extra = ""

        # --------------------------------------------------
        # Build table
        # --------------------------------------------------

        return f"""
    | Target | RA (α) | Dec (δ) | Observatory | Weather losses | Airmass (max value, min dur.) | Moon (sep, Min FLI) | Night def. | Reference time{header_extra}
    |:------:|:------:|:-------:|:-----------:|:--------------:|:-----------------------------:|:-------------------:|:----------:|:--------------:{sep_extra}
    | **{star.name}** | {star.ra} | {star.dec} | {inst.observatory.name} | {app_state.weather_losses_mode} | < {c.max_airmass} for {c.min_duration} | {c.min_moon_separation}° if > {c.ignore_moon_if_fli_below} | {app_state.night_definition} | {ref_time_str}{row_extra}
    """

    context_md = pn.pane.Markdown(
        "",
        sizing_mode="stretch_width",
    )

    def _make_precision_context_md(app_state: AppState) -> str:
        if app_state.star is None or app_state.instrument is None:
            return ""

        star = app_state.star
        inst = app_state.instrument
        exptime = app_state.exposure_time
        pp = app_state.planet_params

        # ---------------------------------
        # Exposure time
        # ---------------------------------
        exptime_str = f"{exptime:.0f} s" if exptime is not None else "--"

        # ---------------------------------
        # Planet parameters (with fallback)
        # ---------------------------------
        if pp is not None and pp.planet_mass_mjup is not None:
            planet_mass_str = f"{pp.planet_mass_mjup:.3g}"
        else:
            planet_mass_str = "--"

        if pp is not None and pp.orbital_period_days is not None:
            period_str = f"{pp.orbital_period_days:.3g}"
        else:
            period_str = "--"

        if pp is not None and pp.stellar_mass_msun is not None:
            stellar_mass_str = f"{pp.stellar_mass_msun:.3g}"
        else:
            stellar_mass_str = "--"

        # ---------------------------------
        # Build Markdown table
        # ---------------------------------
        return f"""
    | V mag | SpTp | Instrument | Exp. time | Mp [MJup] | P [days] | M⋆ [MSun] |
    |:-----:|:----:|:----------:|:---------:|:---------:|:--------:|:---------:|
    | **{star.vmag:.2f}** | **{star.sptype}** | **{inst.name}** | **{exptime_str}** | **{planet_mass_str}** | **{period_str}** | **{stellar_mass_str}** |
    """

    # ---------------------------------
    # enable/disable compute buttons
    # ---------------------------------
    def _update_buttons(*_):
        compute_obs_button.disabled = (
                not app_state.star_coords_valid
                or app_state.is_computing_observability
        )

        compute_prec_button.disabled = (
                not app_state.star_vmag_defined
                or app_state.is_computing_precision
        )

    app_state.param.watch(
        _update_buttons,
        ["star_coords_valid", "star_vmag_defined", "is_computing_observability", "is_computing_precision"],
    )

    def _update_context(event):
        if event.name == "observability":
            context_md.object = _make_observability_context_md(app_state)

        elif event.name == "precision_result":
            context_md.object = _make_precision_context_md(app_state)

    app_state.param.watch(_update_context, ["observability", "precision_result"])

    # ---------------------------------
    # Layout
    # ---------------------------------
    title = pn.Column(pn.pane.HTML(
        """
        <div style="line-height: 1.1;">
            <h2 style="margin: 0;">EXOPTIMA</h2>
            <div style="font-size: 0.85em; color: #666; margin-top: 2px;">
                Planning mode
            </div>
        </div>
        """
    ))

    app_title = make_app_title("planning")

    return pn.Row(
        app_title,
        pn.Spacer(width=20),
        pn.Column(
            pn.Spacer(height=10),
            pn.Row(compute_obs_button, compute_prec_button),
            pn.Spacer(height=8),
            pn.Row(scope_select, status_md),
        ),
        pn.Spacer(width=30),
        pn.Column(
            pn.Spacer(height=20),
            context_md,
            sizing_mode="stretch_width",
        ),
        sizing_mode="stretch_width",
    )


# ---------------------------------
# Display
# ---------------------------------

def make_display_tab(
    plot_pane,
    stats_pane,
    header_pane,
    plot_save_filename="plot.pdf",
    stats_save_filename="summary.txt",
    app_state=None,
):
    plot_view = make_save_button(
        plot_pane, plot_save_filename, header_pane, app_state
    )
    summary_view = make_save_button(
        stats_pane, stats_save_filename, header_pane, app_state
    )

    plot_section = pn.Column(
        plot_view,
        sizing_mode="stretch_both",
        styles={
            "flex": f"0 0 {DISPLAY_MAIN_FRACTION * 100:.0f}%",
            "min-height": "0",
        },
    )

    summary_section = pn.Column(
        summary_view,
        sizing_mode="stretch_width",
        styles={
            "flex": f"0 0 {(1. - DISPLAY_MAIN_FRACTION) * 100:.0f}%",
            "min-height": "0",
        },
    )

    return pn.Column(
        plot_section,
        make_divider(),
        summary_section,
        sizing_mode="stretch_both",
    )


#####

def make_daily_observability_tab(app_state: AppState):

    plot_pane = pn.pane.Matplotlib(min_height=300, sizing_mode="stretch_both")
    stats_md = pn.pane.Markdown("### Summary\nNo data yet.")

    def update_daily_observability(*_):
        obs = getattr(app_state, "observability", None)
        if obs is None:
            return

        times = obs.time_grid
        mask = obs.mask

        night_start = obs.night_start
        night_end = obs.night_end

        alt = obs.altitude.to_value(u.deg)

        # ----------------------------
        # Plot
        # ----------------------------

        t_ref = app_state.reference_time

        # Find closest time index
        idx_ref = int(np.argmin(np.abs(times - t_ref)))

        t_ref_dt = times[idx_ref].datetime
        alt_ref = alt[idx_ref]
        is_observable_now = bool(mask[idx_ref])

        # Instantaneous airmass from altitude
        airmass_ref = 1.0 / np.sin(np.deg2rad(alt_ref))

        fig, ax_alt = plt.subplots(figsize=(8, 4), tight_layout=True)

        # --- Daytime shading ---
        ax_alt.axvspan(times[0].datetime, night_start.datetime, color="lightgrey", alpha=0.4)
        ax_alt.axvspan(night_end.datetime, times[-1].datetime, color="lightgrey", alpha=0.4)

        # --- Altitude (left axis) ---
        # Observable (green)
        ax_alt.plot(
            times.datetime, np.where(mask, alt, np.nan),
            color="#2e7d32",  # green
            lw=2.0, label="Observable",
        )

        # Not observable (red)
        ax_alt.plot(
            times.datetime, np.where(~mask, alt, np.nan),
            color="#b00020",  # red
            lw=1.0, ls="--", label="Not observable",
        )

        # --- Reference time vertical line ---
        ax_alt.axvline(
            t_ref_dt,
            color="black", lw=1.0, ls=":", alpha=0.8, zorder=3,
        )

        if is_observable_now:
            ax_alt.scatter(
                t_ref_dt,
                alt_ref,
                s=80, color="#2e7d32", zorder=5,
            )

            ax_alt.annotate(
                f"Airmass = {airmass_ref:.2f}",
                xy=(t_ref_dt, alt_ref),
                xytext=(8, 8),
                textcoords="offset points",
                fontsize=7,
                color="#2e7d32",
                bbox=dict(
                    boxstyle="round,pad=0.2",
                    facecolor="white",
                    edgecolor="#2e7d32",
                    alpha=0.9,
                ),
            )

        ax_alt.set_ylabel("Altitude [deg]", fontsize=9)
        ax_alt.set_ylim(0, 90)
        ax_alt.set_xlim(times.datetime[0], times.datetime[-1])

        # --- Airmass (right axis) ---
        ax_airmass = ax_alt.twinx()

        def alt_from_airmass(x):
            return np.degrees(np.arcsin(1.0 / x))

        airmass_ticks = np.array([1.0, 1.5, 2.0, 3.0, 5.0])
        airmass_tick_alts = alt_from_airmass(airmass_ticks)

        ax_airmass.set_ylim(ax_alt.get_ylim())
        ax_airmass.set_yticks(airmass_tick_alts)
        ax_airmass.set_yticklabels([f"{x:g}" for x in airmass_ticks])
        ax_airmass.set_ylabel("Airmass", fontsize=9)

        # --- Cosmetics ---
        ax_alt.set_xlabel("Time (UT) [h]", fontsize=9)
        ax_alt.tick_params(axis="both", labelsize=8)
        ax_airmass.tick_params(axis="y", labelsize=8)

        ax_alt.legend(fontsize=8, loc="upper left")

        # Night date: use sunset date
        night_date = night_start.to_datetime().date().isoformat()

        # ----------------------------
        # Night label
        # ----------------------------
        ref_time_label = app_state.reference_time.iso[:16] + " UTC"

        ax_alt.text(
            0.98,
            0.95,
            f"Night: {night_date}\nRef: {ref_time_label}",
            transform=ax_alt.transAxes,
            ha="right",
            va="top",
            fontsize=7,
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="white",
                edgecolor="lightgrey",
                alpha=0.9,
            ),
        )

        _add_weather_loss_box(
            ax_alt, app_state, night_start.to_datetime().date(),
            fontsize=6.5, pad=0.2,
        )

        # Time axis formatting: Major ticks: hours
        ax_alt.xaxis.set_major_locator(mdates.HourLocator(interval=1))
        ax_alt.xaxis.set_major_formatter(mdates.DateFormatter("%H"))

        # Keep hour labels horizontal
        plt.setp(ax_alt.get_xticklabels(which="major"), rotation=0, ha="center")

        plot_pane.object = fig
        plt.close(fig)

        def _instant_badge(
            is_ok_now: bool,
            is_ok_tonight: bool,
            t_ref: Time,
        ) -> tuple[str, str]:

            dt_str = t_ref.iso[:16]  # YYYY-MM-DD HH:MM

            if is_ok_now:
                return (
                    f"✔ Observable at {dt_str} UTC",
                    "#2e7d32",
                )

            if is_ok_tonight:
                return (
                    "◷ Observable tonight",
                    "#2e7d32",
                )

            return (
                "✖ Not observable tonight",
                "#b00020",
            )

        def _make_daily_stats_table(app_state: AppState, hours: int, minutes: int) -> str:
            obs = app_state.observability
            verdict_text, verdict_color = _instant_badge(
                is_observable_now,
                obs.is_observable,
                t_ref,
            )

            # Zenith avoidance
            zenith_avoidance_line = ""

            inst = app_state.instrument
            if inst is not None and inst.altaz_mount:
                max_altitude = 90.0 - DEFAULT_ZENITH_AVOIDANCE_DEG

                night_mask = (times >= obs.night_start) & (times <= obs.night_end)

                passes_zenith_zone = np.any(
                    night_mask & (alt > max_altitude)
                )

                if passes_zenith_zone:
                    zenith_avoidance_line = (
                        f"- The target passes through the **zenith-avoidance zone** "
                        f"(altitude > {max_altitude:.1f}°) during the night."
                    )

            # Indices where target is observable
            idx = np.where(mask)[0]

            if len(idx) > 0:
                t_start_obs = times[idx[0]].to_datetime()
                t_end_obs = times[idx[-1]].to_datetime()

                start_str = t_start_obs.strftime("%H:%M")
                end_str = t_end_obs.strftime("%H:%M")

                time_window_str = f"(from {start_str} to {end_str} UT)"
            else:
                time_window_str = "(not observable)"

            # --------------------------------------------------
            # Optional statistics sentence (only if observable)
            # --------------------------------------------------
            extra_stats = ""
            if obs.is_observable:
                extra_stats = f"""
        During the night, the target reaches a **minimum airmass of {obs.min_airmass:.2f}**, a **minimum Moon separation of {obs.min_moon_sep:.1f}°**, with an **average Moon illumination of {obs.mean_fli:.2f}**
        """

            weather_loss, weather_label = _weather_loss_for_date(
                app_state, obs.night_start.to_datetime().date()
            )
            weather_line = ""
            if getattr(app_state, "weather_losses_mode", "None") != "None":
                weather_line = (
                    f"- **Expected weather loss ({weather_label}):** **{weather_loss:.0%}**"
                    if weather_loss is not None
                    else "- **Expected weather loss:** unavailable"
                )

            return f"""
        ### Summary for Night Observability
        <span style="color:{verdict_color}; font-weight:bold;"> {verdict_text} </span>
        (altitude: **{alt_ref:.1f}°**, airmass: **{airmass_ref:.2f}**)

        **Total observable time:** **{hours} h {minutes} min** {time_window_str}

        {zenith_avoidance_line}

        {weather_line}

        {extra_stats}

        **Night:**
        Beginning: **{obs.night_start.iso[11:16]} UT**; End: **{obs.night_end.iso[11:16]} UT**
        Total night duration: **{obs.night_duration.to_value(u.hour):.2f} h**
        """

        # ----------------------------
        # Statistics
        # ----------------------------
        total = obs.observable_time.to(u.minute)
        hours = int(total.to(u.hour).value)
        minutes = int((total - hours * u.hour).to(u.minute).value)

        stats_md.object = _make_daily_stats_table(app_state, hours, minutes)

    #note this does not update when refreence time is changed. For that to happen wt would have to be:
    # app_state.param.watch(
    #     update_daily_observability,
    #     ["observability", "reference_time"],
    # )
    app_state.param.watch(update_daily_observability, ["observability", "weather_losses_mode", "instrument"])

    return make_display_tab(
        plot_pane,
        stats_md,
        app_state.header_pane,
        "NightObs_plot.pdf",
        "NightObs_summary.txt",
        app_state,
    )

#####

def make_monthly_observability_tab(app_state: AppState):

    plot_pane = pn.pane.Matplotlib(sizing_mode="stretch_both")
    stats_md = pn.pane.Markdown("### Monthly summary\nNo data yet.")

    def hours_since_night_start(times: Time, night_start: Time) -> np.ndarray:
        return (times - night_start).to_value(u.hour)

    def night_duration_hours(obs: ObservabilityResult) -> float:
        return obs.night_duration.to_value(u.hour)

    def update_monthly_observability(*_):
        monthly = app_state.monthly_observability
        if monthly is None or not monthly.nights:
            return

        ref_date = app_state.reference_time.to_datetime().date()

        ref_index = next(
            (
                i for i, n in enumerate(monthly.nights)
                if n.date == ref_date
            ),
            None,
        )

        max_night = max(night_duration_hours(n.result) for n in monthly.nights)

        fig, ax = plt.subplots(figsize=(9, 5), tight_layout=True)

        for x, night in enumerate(monthly.nights):
            obs = night.result

            # Time grid relative to night start
            y = hours_since_night_start(obs.time_grid, obs.night_start)

            # Night shading (entire night)
            ax.vlines(
                x,
                0,
                night_duration_hours(obs),
                color="lightgrey",
                linewidth=10,
                alpha=0.4,
                zorder=1,
            )

            # Observable segments plotting
            night_len = night_duration_hours(obs)

            for j in range(len(y) - 1):
                if not obs.mask[j]:
                    continue

                y0 = y[j]
                y1 = y[j + 1]

                # Skip anything fully outside the night
                if y1 <= 0 or y0 >= night_len:
                    continue

                # Clip to night boundaries
                y0c = max(y0, 0.0)
                y1c = min(y1, night_len)

                ax.vlines(
                    x,
                    y0c,
                    y1c,
                    color="#2e7d32",
                    linewidth=6,
                    zorder=3,
                )

        # Time increases downwards, with a 2-hour margin before and after each night
        ax.set_ylim(max_night + 1, -1)

        # Show ticks from 0 h onwards, hiding the -2 h tick
        ax.set_yticks(np.arange(0, max_night + 2, 2))

        # Mark the start of the night
        ax.axhline(0, color="grey", linewidth=0.8, alpha=0.3, zorder=2)

        # Label night start inside the plot
        ax.text(
            0.5,
            0,
            "Night starts",
            transform=ax.get_yaxis_transform(),
            ha="center",
            va="bottom",
            fontsize=7,
            color="grey",
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="white",
                edgecolor="grey",
                alpha=0.8,
            ),
            zorder=5,
        )

        # X-axis: nights and their labeling
        x_positions = np.arange(len(monthly.nights))
        label_positions = x_positions[::MONTH_XLABEL_STEP]

        ax.set_xticks(label_positions)
        ax.set_xticklabels(
            [monthly.nights[i].date.isoformat() for i in label_positions],
            rotation=45,
            ha="right",
            fontsize=8,
        )

        # labeling tonight
        if ref_index is not None:
            ax.text(
                ref_index,
                0.5 * max_night,
                "Tonight",
                rotation=90,
                ha="center",
                va="center",
                fontsize=9,
                fontweight="bold",
                color="#1565c0",
                alpha=0.9,
                zorder=5,
                bbox=dict(
                    boxstyle="round,pad=0.2",
                    facecolor="white",
                    edgecolor="#1565c0",
                    alpha=0.8,
                ),
            )

        ax.set_ylabel("Hours since night start", fontsize=9)
        ax.set_xlabel("Night", fontsize=9)

        _add_weather_loss_box(
            ax, app_state, app_state.reference_time.to_datetime().date()
        )

        plot_pane.object = fig
        plt.close(fig)

        def _make_monthly_stats_table(multi: MultiNightObservability) -> str:
            """
            Create a short textual summary for monthly observability.
            """

            nights = multi.nights

            # Nights with any observability
            observable_nights = [
                n for n in nights if n.result.observable_time > 0 * u.hour
            ]

            n_obs = len(observable_nights)
            n_total = len(nights)

            first_date = nights[0].date.isoformat()
            last_date = nights[-1].date.isoformat()

            if n_obs == 0:
                weather_line = ""
                mode = getattr(app_state, "weather_losses_mode", "None")
                if mode != "None":
                    weather_label = "monthly" if mode == "Monthly average" else "yearly"
                    weather_line = f"- **Expected weather loss ({weather_label}) unavailable.**"
                return f"""
        ### Summary for Monthly Observability

        - Observable nights: **0 / {n_total}**
        - The target is not observable on any night in this period.
        {weather_line}
        """

            # Extract observable hours per night
            obs_hours = np.array([
                n.result.observable_time.to_value(u.hour)
                for n in observable_nights
            ])

            mean_hours = obs_hours.mean()
            total_hours = obs_hours.sum()

            dates = [n.date for n in observable_nights]

            idx_min = int(np.argmin(obs_hours))
            idx_max = int(np.argmax(obs_hours))

            min_hours = obs_hours[idx_min]
            max_hours = obs_hours[idx_max]

            min_date = dates[idx_min].isoformat()
            max_date = dates[idx_max].isoformat()

            # Weather-loss-adjusted totals use the statistics applicable to each night.
            weather_line = ""
            losses, weather_label = _weather_losses_for_nights(app_state, observable_nights)
            if getattr(app_state, "weather_losses_mode", "None") != "None":
                if losses is None:
                    weather_line = (
                        "\\n\\n        - **Expected weather loss (monthly) unavailable.**"
                    )
                else:
                    usable = 1.0 - losses
                    effective_nights = float(np.sum(usable))
                    effective_hours = float(np.sum(obs_hours * usable))
                    weather_line = f"""

        - **Considering {weather_label} weather losses:**
          **{effective_nights:.1f} effective nights**, **{effective_hours:.1f} h total observable time**
        """

            return f"""
        ### Summary for Monthly Observability

        - **Observable nights:** **{n_obs} / {n_total}**
          **Mean observable time per night:** **{mean_hours:.2f} h**
          **Total observable time:** **{total_hours:.2f} h**
          ({first_date} → {last_date})

        - **Maximum observable time:**
          **{max_hours:.2f} h** on **{max_date}**

        - **Minimum observable time:**
          **{min_hours:.2f} h** on **{min_date}**
        {weather_line}
        """

        stats_md.object = _make_monthly_stats_table(monthly)

    app_state.param.watch(update_monthly_observability, ["monthly_observability", "weather_losses_mode", "instrument"])

    return make_display_tab(
        plot_pane,
        stats_md,
        app_state.header_pane,
        "MonthObs_plot.pdf",
        "MonthObs_summary.txt",
        app_state,
    )

def make_yearly_observability_tab(app_state: AppState):

    plot_pane = pn.pane.Matplotlib(sizing_mode="stretch_both")
    stats_md = pn.pane.Markdown("### Yearly summary\nNo data yet.")

    def hours_since_night_start(times: Time, night_start: Time) -> np.ndarray:
        return (times - night_start).to_value(u.hour)

    def night_duration_hours(obs: ObservabilityResult) -> float:
        return obs.night_duration.to_value(u.hour)

    def update_yearly_observability(*_):
        yearly = app_state.yearly_observability
        if yearly is None or not yearly.nights:
            return

        ref_date = app_state.reference_time.to_datetime().date()

        ref_index = next(
            (i for i, n in enumerate(yearly.nights) if n.date == ref_date),
            None,
        )

        max_night = max(night_duration_hours(n.result) for n in yearly.nights)

        fig, ax = plt.subplots(figsize=(9, 5), tight_layout=True)

        for x, night in enumerate(yearly.nights):
            obs = night.result
            y = hours_since_night_start(obs.time_grid, obs.night_start)
            night_len = night_duration_hours(obs)

            # Night shading
            ax.vlines(
                x,
                0,
                night_len,
                color="lightgrey",
                linewidth=10,
                alpha=0.4,
                zorder=1,
            )

            # Observable segments
            for j in range(len(y) - 1):
                if not obs.mask[j]:
                    continue

                y0 = y[j]
                y1 = y[j + 1]

                if y1 <= 0 or y0 >= night_len:
                    continue

                y0c = max(y0, 0.0)
                y1c = min(y1, night_len)

                ax.vlines(
                    x,
                    y0c,
                    y1c,
                    color="#2e7d32",
                    linewidth=6,
                    zorder=3,
                )

        # Time increases downwards, with a 2-hour margin before and after each night
        ax.set_ylim(max_night + 1, -1)

        # Show ticks from 0 h onwards, hiding the -2 h tick
        ax.set_yticks(np.arange(0, max_night + 2, 2))

        # Mark the start of the night
        ax.axhline(0, color="grey", linewidth=0.8, alpha=0.3, zorder=2)

        # Label night start inside the plot
        ax.text(
            0.5,
            0,
            "Night starts",
            transform=ax.get_yaxis_transform(),
            ha="center",
            va="bottom",
            fontsize=7,
            color="grey",
            bbox=dict(
                boxstyle="round,pad=0.3",
                facecolor="white",
                edgecolor="grey",
                alpha=0.8,
            ),
            zorder=5,
        )

        # X axis labeling (sparse, yearly scale)
        x_positions = np.arange(len(yearly.nights))
        step = max(1, len(x_positions) // 12)  # ~monthly labels
        label_positions = x_positions[::step]


        ax.set_xticks(label_positions)
        ax.set_xticklabels(
            [yearly.nights[i].date.isoformat() for i in label_positions],
            rotation=45,
            ha="right",
            fontsize=8,
        )

        # --------------------------------------------------
        # Top axis: month boundaries and labels
        # --------------------------------------------------
        from collections import defaultdict
        import calendar

        # Map (year, month) -> list of x indices
        month_to_indices = defaultdict(list)
        for i, n in enumerate(yearly.nights):
            key = (n.date.year, n.date.month)
            month_to_indices[key].append(i)

        # Create twin axis on top
        ax_top = ax.twiny()
        ax_top.set_xlim(ax.get_xlim())

        month_centers = []
        month_labels = []
        month_boundaries = []

        for (year, month), indices in month_to_indices.items():
            start = min(indices)
            end = max(indices)

            # boundaries at start and end of month block
            month_boundaries.append(start - 0.5)
            month_boundaries.append(end + 0.5)

            # center position for label
            center = 0.5 * (start + end)
            month_centers.append(center)

            label = calendar.month_abbr[month]
            month_labels.append(label)

        # Draw vertical boundary lines
        for xb in sorted(set(month_boundaries)):
            ax.axvline(x=xb, color="lightgrey", lw=0.8, ls=":", zorder=0)

        # Set month labels on top axis
        ax_top.set_xticks(month_centers)
        ax_top.set_xticklabels(month_labels, fontsize=9)
        ax_top.tick_params(axis="x", length=0)

        ax_top.set_xlabel("Month", fontsize=10, labelpad=6)

        # "Tonight" label
        if ref_index is not None:
            ax.text(
                ref_index,
                0.5 * max_night,
                "Tonight",
                rotation=90,
                ha="center",
                va="center",
                fontsize=9,
                fontweight="bold",
                color="#1565c0",
                alpha=0.9,
                zorder=5,
                bbox=dict(
                    boxstyle="round,pad=0.2",
                    facecolor="white",
                    edgecolor="#1565c0",
                    alpha=0.8,
                ),
            )

        ax.set_ylabel("Hours since night start", fontsize=9)
        ax.set_xlabel("Night", fontsize=9)

        mode = getattr(app_state, "weather_losses_mode", "None")
        inst = getattr(app_state, "instrument", None)
        weather_stats = getattr(
            getattr(inst, "observatory", None), "weather_statistics", None
        )
        if mode != "None":
            if weather_stats is None:
                weather_text = "Expected weather loss (yearly) unavailable"
            elif mode == "Yearly average":
                loss = 1.0 - weather_stats.yearly_usable_fraction
                weather_text = f"Expected weather loss (yearly average): {loss:.0%}"
            elif weather_stats.monthly_usable_fraction:
                monthly_losses = [
                    1.0 - value
                    for value in weather_stats.monthly_usable_fraction.values()
                ]
                weather_text = (
                    "Expected weather loss (monthly range): "
                    f"{min(monthly_losses):.0%}–{max(monthly_losses):.0%}"
                )
            else:
                weather_text = "Expected weather loss (monthly) unavailable"

            ax.text(
                0.02, 0.02, weather_text, transform=ax.transAxes,
                ha="left", va="bottom", fontsize=7,
                bbox=dict(boxstyle="round,pad=0.3", facecolor="white",
                          edgecolor="lightgrey", alpha=0.9),
            )

        plot_pane.object = fig
        plt.close(fig)

        # ----------------------------
        # Statistics
        # ----------------------------

        def _make_yearly_stats_table(multi: MultiNightObservability) -> str:

            nights = multi.nights
            observable_nights = [n for n in nights if n.result.observable_time > 0 * u.hour]

            n_obs = len(observable_nights)
            n_total = len(nights)
            frac = n_obs / float(n_total) if n_total > 0 else 0.0

            first_date = nights[0].date.isoformat()
            last_date = nights[-1].date.isoformat()

            if n_obs == 0:
                weather_line = ""
                mode = getattr(app_state, "weather_losses_mode", "None")
                if mode != "None":
                    weather_label = "monthly" if mode == "Monthly average" else "yearly"
                    weather_line = f"- **Expected weather loss ({weather_label}) unavailable.**"
                return f"""
        ### Summary for Yearly Observability

        - **Observable night fraction:** **0.0%**
        - The target is not observable on any night in this period.
        {weather_line}
        """

            obs_hours = np.array([
                n.result.observable_time.to_value(u.hour)
                for n in observable_nights
            ])

            total_hours = obs_hours.sum()
            mean_hours = obs_hours.mean()

            idx_min = int(np.argmin(obs_hours))
            idx_max = int(np.argmax(obs_hours))

            min_hours = obs_hours[idx_min]
            max_hours = obs_hours[idx_max]

            min_date = observable_nights[idx_min].date.isoformat()
            max_date = observable_nights[idx_max].date.isoformat()

            # Weather-loss-adjusted totals use the statistics applicable to each night.
            weather_line = ""
            losses, weather_label = _weather_losses_for_nights(app_state, observable_nights)
            if getattr(app_state, "weather_losses_mode", "None") != "None":
                if losses is None:
                    weather_line = (
                        "\\n\\n        - **Expected weather loss (yearly) unavailable.**"
                    )
                else:
                    usable = 1.0 - losses
                    effective_nights = float(np.sum(usable))
                    effective_hours = float(np.sum(obs_hours * usable))
                    weather_line = f"""

        - **Considering {weather_label} weather losses:**
          **{effective_nights:.1f} effective nights**, **{effective_hours:.1f} h total observable time**
        """

            return f"""
        ### Summary for Yearly Observability

        - **Observable night fraction:** **{frac:.1%}**
        - **Total observable time:** **{total_hours:.2f} h**
        - **Mean observable time per night:** **{mean_hours:.2f} h**
        ({first_date} → {last_date})

        - **Maximum observable time:**
        **{max_hours:.2f} h** on **{max_date}**

        - **Minimum observable time:**
        **{min_hours:.2f} h** on **{min_date}**
        {weather_line}
        """

        stats_md.object = _make_yearly_stats_table(yearly)

    app_state.param.watch(update_yearly_observability, ["yearly_observability", "weather_losses_mode", "instrument"])

    return make_display_tab(
        plot_pane,
        stats_md,
        app_state.header_pane,
        "YearObs_plot.pdf",
        "YearObs_summary.txt",
        app_state,
    )

def make_precision_tab(app_state: AppState):

    plot_pane = pn.pane.Matplotlib(sizing_mode="stretch_both")
    stats_md = pn.pane.Markdown("### RV Precision\nNo data yet.")

    def update_precision_display(event=None):
        result = app_state.precision_result
        if result is None:
            return

        # --------------------------------------------------
        # Unpack results (single source of truth)
        # --------------------------------------------------

        times = result["times"]                 # seconds
        snr_vals = result["snr_curve"]
        rv_vals = result["rv_curve"]
        req = result["requested"]
        K_cases = result["K_cases"]
        detectability = result["detectability"]

        t_req = app_state.exposure_time  # seconds

        snr_req = req["snr"]
        rv_req = req["rv_precision"]
        scaled_from = req.get("scaled_from", "—")
        throughput = req.get("throughput")
        T_airmass = req.get("airmass_transmission")
        T_fiber = req.get("fiber_coupling")
        k_ext = req.get("extinction_coeff")
        seeing_eff = req.get("seeing_eff")

        # --------------------------------------------------
        # Figure layout: 2x2 grid
        # --------------------------------------------------

        fig = plt.figure(figsize=(11, 6), tight_layout=True)
        gs = fig.add_gridspec(2, 2, width_ratios=[2.2, 1.2])

        ax_snr = fig.add_subplot(gs[0, 0])
        ax_rv  = fig.add_subplot(gs[1, 0], sharex=ax_snr)
        ax_sig = fig.add_subplot(gs[:, 1])

        # --------------------------------------------------
        # --- SNR plot (top-left) ---
        # --------------------------------------------------

        ax_snr.plot(times / 60.0, snr_vals, lw=2)
        ax_snr.scatter([t_req / 60.0], [snr_req], s=80, zorder=5)
        ax_snr.set_ylabel("S/N", fontsize=9)
        ax_snr.grid(alpha=0.3)

        snr_min = np.nanmin(snr_vals)
        ymax = np.nanmax(snr_vals) * 1.05

        # Red zone: SNR < 30
        if snr_min < 30:
            ax_snr.axhspan(0, 30, alpha=0.15, zorder=0)

        # Orange zone: 30 <= SNR < 50
        if snr_min < 50:
            ax_snr.axhspan(30, 50, alpha=0.15, zorder=0)

        ax_snr.set_ylim(bottom=0, top=ymax)

        ax_snr.annotate(
            f"S/N = {snr_req:.1f}",
            xy=(t_req / 60.0, snr_req),
            xytext=(8, 8),
            textcoords="offset points",
            fontsize=8,
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.9),
        )

        # --------------------------------------------------
        # --- RV precision plot (bottom-left) ---
        # --------------------------------------------------

        ax_rv.plot(times / 60.0, rv_vals, lw=2)
        ax_rv.scatter([t_req / 60.0], [rv_req], s=80, zorder=5)
        ax_rv.set_ylabel("RV precision [m/s]", fontsize=9)
        ax_rv.set_xlabel("Exposure time [min]", fontsize=9)
        ax_rv.grid(alpha=0.3)

        ax_rv.annotate(
            f"RV = {rv_req:.2f} m/s",
            xy=(t_req / 60.0, rv_req),
            xytext=(8, 8),
            textcoords="offset points",
            fontsize=8,
            bbox=dict(boxstyle="round,pad=0.2", facecolor="white", alpha=0.9),
        )

        # --- Horizontal K lines if available ---
        if K_cases is not None:
            ax_rv.axhline(
                K_cases["optimistic"],
                ls="--",
                lw=1.5,
                label="K (optimistic)",
            )
            ax_rv.axhline(
                K_cases["realistic"],
                ls=":",
                lw=1.5,
                label="K (realistic)",
            )
            ax_rv.legend(fontsize=8, loc="upper right")

        # --------------------------------------------------
        # --- Detection significance plot (right) ---
        # --------------------------------------------------

        ax_sig.set_title("Detectability", fontsize=10)

        if detectability is not None:

            sig_opt = detectability["optimistic"]
            sig_real = detectability["realistic"]

            ax_sig.plot(times / 60.0, sig_opt, lw=2, label="Optimistic")
            ax_sig.plot(times / 60.0, sig_real, lw=2, ls="--", label="Realistic")

            ax_sig.axhline(1.0, lw=1, ls=":")
            ax_sig.set_ylabel("Detection significance (K / σRV)", fontsize=9)
            ax_sig.set_xlabel("Exposure time [min]", fontsize=9)
            ax_sig.grid(alpha=0.3)
            ax_sig.legend(fontsize=8)

        else:
            ax_sig.text(
                0.5, 0.5,
                "Planet mass and period\nnot defined",
                ha="center",
                va="center",
                transform=ax_sig.transAxes,
                fontsize=9,
                color="#666",
            )
            ax_sig.set_axis_off()

        # --------------------------------------------------
        # Finalize plot
        # --------------------------------------------------

        plot_pane.object = fig
        plt.close(fig)

        # --------------------------------------------------
        # Statistics pane
        # --------------------------------------------------

        conditions = app_state.conditions

        stats_lines = [
            "#### Observing conditions",
            f'- **Airmass:** **{conditions.airmass_rv:.2f}**',
            f'- **Seeing @ 550 nm:** **{conditions.seeing_arcsec:.2f}"**',
            f"- **S/N at {t_req / 60:.1f} min:** **{snr_req:.2f}**",
            f"- **RV precision at {t_req / 60:.1f} min:** **{rv_req:.2f} m/s**",
            f"- **Scaled from:** **{scaled_from}**",
        ]

        # --------------------------------------------------
        # Throughput diagnostics
        # --------------------------------------------------

        if throughput is not None:
            stats_lines.append("")
            stats_lines.append("#### Throughput corrections")

            if T_airmass is not None and T_fiber is not None:
                stats_lines.append(
                    f"- **Total throughput factor:** **{100*throughput:.1f}%** "
                    f"(Airmass transmission: **{100*T_airmass:.1f}%** × "
                    f"Fiber coupling: **{100*T_fiber:.1f}%**)"
                )
            elif T_airmass is not None:
                stats_lines.append(
                    f"- **Airmass transmission:** **{100*T_airmass:.1f}%**"
                )
            elif T_fiber is not None:
                stats_lines.append(
                    f"- **Fiber coupling:** **{100*T_fiber:.1f}%**"
                )

            if seeing_eff is not None:
                stats_lines.append(
                    f'- **Effective seeing at λ_eff:** **{seeing_eff:.2f}"**'
                )

        if K_cases is not None:
            stats_lines.append("")
            stats_lines.append(f"- **K (optimistic):** **{K_cases['optimistic']:.2f} m/s**")
            stats_lines.append(f"- **K (realistic):** **{K_cases['realistic']:.2f} m/s**")
            stats_lines.append(
                f"- **Detection significance (optimistic):** **{K_cases['optimistic']/rv_req:.2f} σ**"
            )
            stats_lines.append(
                f"- **Detection significance (realistic):** **{K_cases['realistic']/rv_req:.2f} σ**"
            )

        stats_md.object = "### RV Precision Summary\n\n" + "\n".join(stats_lines)

    # ONLY watch precision_result
    app_state.param.watch(update_precision_display, ["precision_result"])

    return make_display_tab(
        plot_pane,
        stats_md,
        app_state.header_pane,
        "RVPrecision_plot.pdf",
        "RVPrecision_summary.txt",
        app_state,
    )

# general display output tabs

def make_output_tabs(app_state: AppState):
    daily = make_daily_observability_tab(app_state)
    monthly = make_monthly_observability_tab(app_state)
    yearly = make_yearly_observability_tab(app_state)
    precision = make_precision_tab(app_state)

    tabs = pn.Tabs(
        ("Daily Observability", daily),
        ("Monthly Observability", monthly),
        ("Yearly Observability", yearly),
        ("RV precision", precision),
        sizing_mode="stretch_both",
    )

    return tabs
