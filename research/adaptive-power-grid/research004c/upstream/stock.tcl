# Synthetic upstream capability probe. No external PDK is required.
set here [file dirname [info script]]
set out "/tmp/openroad-pdn"
if {[info exists ::env(STOCK_PDN_OUT)]} { set out $::env(STOCK_PDN_OUT) }
file mkdir $out
read_lef [file join $here chip.lef]
read_def [file join $here chip.def]
read_liberty [file join $here chip.lib]
set_voltage_domain -power VDD -ground VSS
set aligned [expr {[info exists ::env(STOCK_PDN_RECIPE)] && $::env(STOCK_PDN_RECIPE) eq "pin-aligned"}]
set polarity {}
if {$aligned} { set polarity {-starts_with POWER} }
define_pdn_grid -name top -pins {M9 M10} {*}$polarity
add_pdn_stripe -grid top -layer M9 -width 1.2 -spacing 4.8 -pitch 12 -offset 2 {*}$polarity
add_pdn_stripe -grid top -layer M10 -width 1.2 -spacing 4.8 -pitch 12 -offset 2 {*}$polarity
add_pdn_connect -grid top -layers {M9 M10} -fixed_vias {P9}
pdngen
write_def [file join $out layout.def]
set block [ord::get_db_block]
foreach net_name {VDD VSS} {
  set count 0
  set net [$block findNet $net_name]
  foreach swire [$net getSWires] { incr count [llength [$swire getWires]] }
  if {$count == 0} { error "PDNGEN emitted no geometry for $net_name" }
  puts "PDNGEN_GEOMETRY $net_name $count"
  if {[catch {check_power_grid -net $net_name -dont_require_terminals} why]} {
    puts "PSM_CONNECTIVITY_REJECTED $net_name $why"
  } else {
    puts "PSM_CONNECTIVITY_EXECUTED $net_name"
  }
}
set_pdnsim_net_voltage -net VDD -voltage 1.0
set_pdnsim_net_voltage -net VSS -voltage 0.0
set_pdnsim_inst_power -inst afe -power 0.00058
set_pdnsim_inst_power -inst filter -power 0.00090
foreach net {VDD VSS} {
  set source {-source_type FULL}
  if {$aligned} { set source [list -vsrc [file join $here ${net}.loc]] }
  if {[catch {analyze_power_grid -net $net {*}$source -enable_em -voltage_file [file join $out ${net}-voltage.csv] -em_outfile [file join $out ${net}-current.csv]} why]} {
    puts "PSM_ANALYSIS_REJECTED $net $why"
  } else {
    puts "PSM_ANALYSIS_EXECUTED $net"
    write_pg_spice -net $net {*}$source [file join $out ${net}.spice]
  }
}
