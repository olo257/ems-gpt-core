import copy
import unittest
from economic_constraints import audit_stage,stage_model

INV=dict(grid_kwh=6.,grid_cost_pln=9.6,pv_kwh=0.,pv_cost_pln=0.,unknown_kwh=0.)
def row(load=0,pv=0,buy=.3,sell=.1,b=False,s=False,feed=False):
    return dict(forecast_load_kwh=load,forecast_heat_pump_load_kwh=0.,forecast_pv_total_kwh=pv,
                price_buy_pln_kwh=buy,price_sell_pln_kwh=sell,buy_window=b,sale_window=s,economic_grid_feed=feed)
def params(n,terminal=15,caps=None):
    return dict(initial_soc_pct=40.,capacity_kwh=15,reserve_pct=15.,eta_c=.9,eta_d=.9,
                degradation=.08,min_margin=.03,max_power_kw=5,slot_minutes=15,soc_step_pct=.1,
                max_grid_import_kw=12,max_soc_pct=100,required_soc_pcts=[15.]*n,
                terminal_soc_pct=terminal,sale_floor_pct=[15.]*n,battery_sales_enabled=True,
                full_volume_soc_caps=caps or [100.]*n,minimum_soc_targets=None)
def flow(q,**kwargs):
    f=dict(grid_charge_kwh=0.,pv_to_bat_kwh=0.,grid_load_kwh=0.,battery_to_load_kwh=0.,
           battery_sell_kwh=0.,pv_export_kwh=0.,pv_curtail_kwh=0.,soc_end_unit=q)
    f.update(kwargs); return f

class Tests(unittest.TestCase):
    def test_full_buy(self):
        r=[row(b=True)]
        result=stage_model(r,params(1),47.5)
        self.assertEqual(result['status'],0)
        self.assertAlmostEqual(result['flows'][0]['grid_charge_kwh'],1.25)
        self.assertFalse(audit_stage(r,result['flows'],params(1),INV)['errors'])
    def test_partial_buy_not_feasible(self):
        self.assertEqual(stage_model([row(b=True)],params(1),42.)['status'],2)
    def test_buy_cap(self):
        r=[row(b=True)];p=params(1,caps=[42.])
        v=stage_model(r,p,42.)
        self.assertEqual(v['status'],0)
        self.assertFalse(audit_stage(r,v['flows'],p,INV)['errors'])
    def test_no_buy(self):
        self.assertEqual(stage_model([row()],params(1),47.5)['status'],2)
    def test_pv_first(self):
        r=[row(pv=1.)];v=stage_model(r,params(1),46.)
        self.assertEqual(v['status'],0)
        self.assertAlmostEqual(v['flows'][0]['pv_to_bat_kwh'],1.)
        self.assertEqual(stage_model(r,params(1),40.)['status'],2)
    def test_negative_pv_curtail(self):
        r=[row(pv=1.,sell=-.1)];v=stage_model(r,params(1),40.)
        self.assertEqual(v['status'],0)
        self.assertAlmostEqual(v['flows'][0]['pv_curtail_kwh'],1.)
    def test_feed_no_discharge(self):
        r=[row(load=.27,feed=True)]
        v=stage_model(r,params(1),40.)
        self.assertFalse(audit_stage(r,v['flows'],params(1),INV)['errors'])
        self.assertEqual(stage_model(r,params(1),38.)['status'],2)
    def test_feed_expensive_rejected(self):
        r=[row(load=.27,feed=True,buy=2.)]
        self.assertIn('0:grid_feed_value',audit_stage(r,[flow(400,grid_load_kwh=.27)],params(1),INV)['errors'])
    def test_partial_buy_audit(self):
        self.assertIn('0:full_buy',audit_stage([row(b=True)],[flow(420,grid_charge_kwh=1/3)],params(1),INV)['errors'])
    def test_fifo_unprofitable(self):
        r=[row(b=True,buy=1.),row(s=True,sell=.5)]
        f=[flow(475,grid_charge_kwh=1.25),flow(400,battery_sell_kwh=1.0125)]
        a=audit_stage(r,f,params(2),INV)
        self.assertIn('fifo_loss',a['errors'])
    def test_pv_headroom(self):
        r=[row(pv=1.)];a=audit_stage(r,[flow(400,pv_export_kwh=1.)],params(1),INV)
        self.assertIn('0:pv_priority',a['errors'])
        self.assertAlmostEqual(a['pv_headroom'][0]['headroom_before_kwh'],9.)
    def test_no_voluntary_import(self):
        a=audit_stage([row(load=.27)],[flow(400,grid_load_kwh=.27)],params(1),INV)
        self.assertIn('0:voluntary_native_import',a['errors'])
if __name__=='__main__':unittest.main()
